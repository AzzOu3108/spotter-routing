"""Tests for trips.domain.eta (DEV-10)."""

import logging
from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from trips.domain.errors import DomainError
from trips.domain.eta import (
    DrivingTimeline,
    EtaMethod,
    build_timeline,
    estimate_eta,
    exceeds_driving_limit,
    truck_position_at,
)
from trips.domain.geo import build_route_geometry
from trips.domain.models import LatLon, Route, RouteSection, RouteSource

EASTERN_STANDARD = timezone(timedelta(hours=-5))
CHICAGO = ZoneInfo("America/Chicago")
DEPARTURE = datetime(2026, 12, 7, 8, 0, tzinfo=EASTERN_STANDARD)
START, END = LatLon(0.0, 0.0), LatLon(0.0, 2.0)


def _route(
    distance_miles: float = 100.0,
    duration_seconds: float = 7200.0,
    sections: tuple[RouteSection, ...] = (),
) -> Route:
    return Route(
        route_id="route_1",
        geometry=build_route_geometry([START, END], distance_miles),
        distance_miles=distance_miles,
        duration_seconds=duration_seconds,
        source=RouteSource.PROVIDER,
        sections=sections,
    )


# Uneven speed: the first 50 miles take 1 h (50 mph), the last 50 take 30 min (100 mph).
UNEVEN = (RouteSection(50.0, 3600.0), RouteSection(50.0, 1800.0))


# --- ETA ------------------------------------------------------------------------------


def test_v1_0_example_distance_weighted() -> None:
    # 100 mi route, 2 h, no sections: the 50 mi checkpoint is 1 h after departure.
    timeline = build_timeline(_route())
    assert timeline.method is EtaMethod.DISTANCE_WEIGHTED
    assert estimate_eta(timeline, DEPARTURE, 50.0) == DEPARTURE + timedelta(hours=1)
    assert estimate_eta(timeline, DEPARTURE, 100.0) == DEPARTURE + timedelta(hours=2)


@pytest.mark.parametrize(
    ("distance", "expected_seconds"),
    [(0.0, 0), (25.0, 1800), (50.0, 3600), (75.0, 4500), (100.0, 5400)],
)
def test_section_based_eta_follows_uneven_speeds(distance: float, expected_seconds: int) -> None:
    timeline = build_timeline(_route(duration_seconds=5400.0, sections=UNEVEN))
    assert timeline.method is EtaMethod.PROVIDER_SECTIONS
    assert estimate_eta(timeline, DEPARTURE, distance) == DEPARTURE + timedelta(
        seconds=expected_seconds
    )


@pytest.mark.parametrize("departure", [DEPARTURE, datetime(2026, 12, 7, 8, 0, tzinfo=CHICAGO)])
def test_departure_eta_is_the_departure_with_its_offset(departure: datetime) -> None:
    eta = estimate_eta(build_timeline(_route()), departure, 0.0)
    assert eta == departure
    assert eta.utcoffset() == departure.utcoffset()
    assert eta.tzinfo == departure.tzinfo


def test_eta_across_daylight_saving_change_uses_real_elapsed_time() -> None:
    # US DST starts 2026-03-08 at 02:00 local (clocks jump to 03:00).
    departure = datetime(2026, 3, 8, 0, 0, tzinfo=CHICAGO)  # CST, UTC-6
    timeline = build_timeline(_route(duration_seconds=4 * 3600.0))

    arrival = estimate_eta(timeline, departure, 100.0)

    assert arrival == datetime(2026, 3, 8, 5, 0, tzinfo=CHICAGO)  # 4 real hours later
    assert arrival.utcoffset() == timedelta(hours=-5)  # now CDT
    assert arrival.astimezone(UTC) - departure.astimezone(UTC) == timedelta(hours=4)


def test_elapsed_time_is_rounded_to_whole_seconds_half_up() -> None:
    timeline = build_timeline(_route(duration_seconds=7201.0))  # 50 mi -> 3600.5 s
    assert estimate_eta(timeline, DEPARTURE, 50.0) == DEPARTURE + timedelta(seconds=3601)


def test_naive_departure_is_rejected() -> None:
    with pytest.raises(DomainError, match="timezone-aware"):
        estimate_eta(build_timeline(_route()), datetime(2026, 12, 7, 8, 0), 10.0)


def test_negative_distance_is_rejected() -> None:
    with pytest.raises(DomainError, match=">= 0"):
        estimate_eta(build_timeline(_route()), DEPARTURE, -1.0)


def test_distance_beyond_the_end_arrives_at_the_end_time() -> None:
    assert estimate_eta(build_timeline(_route()), DEPARTURE, 150.0) == DEPARTURE + timedelta(
        hours=2
    )


def test_long_trip_beyond_48_hours() -> None:
    timeline = build_timeline(_route(distance_miles=3000.0, duration_seconds=60 * 3600.0))
    assert estimate_eta(timeline, DEPARTURE, 3000.0) == DEPARTURE + timedelta(hours=60)


# --- Timeline construction ------------------------------------------------------------


def test_sections_are_rescaled_to_the_route_totals(caplog: pytest.LogCaptureFixture) -> None:
    # Provider sections add up to 99 mi / 5300 s, the route says 100 mi / 5400 s.
    sections = (RouteSection(49.5, 3500.0), RouteSection(49.5, 1800.0))
    with caplog.at_level(logging.WARNING, logger="trips.domain.eta"):
        timeline = build_timeline(_route(duration_seconds=5400.0, sections=sections))

    assert timeline.total_miles == 100.0
    assert timeline.total_seconds == 5400.0
    assert estimate_eta(timeline, DEPARTURE, 100.0) == DEPARTURE + timedelta(seconds=5400)
    assert "rescaling" in caplog.text


def test_small_section_rounding_is_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    sections = (RouteSection(50.0, 3600.0), RouteSection(49.99, 1800.0))
    with caplog.at_level(logging.WARNING, logger="trips.domain.eta"):
        build_timeline(_route(duration_seconds=5400.0, sections=sections))
    assert caplog.text == ""


def test_zero_length_and_zero_duration_sections() -> None:
    # 10 mi drive, a 5-minute stop at mile 10, then a stretch the provider timed at zero.
    sections = (RouteSection(10.0, 600.0), RouteSection(0.0, 300.0), RouteSection(10.0, 0.0))
    timeline = build_timeline(
        _route(distance_miles=20.0, duration_seconds=900.0, sections=sections)
    )

    assert timeline.elapsed_seconds_at(10.0) == 600.0  # first arrival at the stop
    assert timeline.elapsed_seconds_at(5.0) == 300.0
    assert timeline.distance_at(700.0) == 10.0  # waiting at the stop
    assert timeline.elapsed_seconds_at(15.0) == 900.0  # inside the zero-duration stretch


@pytest.mark.parametrize(
    "sections",
    [(), (RouteSection(0.0, 0.0),), (RouteSection(0.0, 100.0),), (RouteSection(100.0, 0.0),)],
)
def test_unusable_sections_fall_back_to_distance_weighted(
    sections: tuple[RouteSection, ...],
) -> None:
    assert build_timeline(_route(sections=sections)).method is EtaMethod.DISTANCE_WEIGHTED


def test_distance_and_time_are_inverse() -> None:
    timeline = build_timeline(_route(duration_seconds=5400.0, sections=UNEVEN))
    for distance in (0.0, 12.5, 50.0, 63.2, 99.9, 100.0):
        assert timeline.distance_at(timeline.elapsed_seconds_at(distance)) == pytest.approx(
            distance
        )


@pytest.mark.parametrize(
    ("miles", "seconds", "message"),
    [
        ((0.0,), (0.0,), "at least 2"),
        ((0.0, 1.0), (0.0,), "at least 2"),
        ((1.0, 2.0), (0.0, 1.0), "start at 0"),
        ((0.0, 2.0, 1.0), (0.0, 1.0, 2.0), "never decrease"),
        ((0.0, 0.0), (0.0, 1.0), "positive distance"),
    ],
)
def test_timeline_validation(
    miles: tuple[float, ...], seconds: tuple[float, ...], message: str
) -> None:
    with pytest.raises(DomainError, match=message):
        DrivingTimeline(EtaMethod.PROVIDER_SECTIONS, miles, seconds)


# --- Truck position -------------------------------------------------------------------


def test_truck_position_during_and_after_the_trip() -> None:
    route = _route()
    timeline = build_timeline(route)

    halfway = truck_position_at(route, timeline, DEPARTURE, DEPARTURE + timedelta(hours=1))
    assert halfway.distance_from_start_miles == pytest.approx(50.0)
    assert halfway.position.lon == pytest.approx(1.0)
    assert not halfway.arrived

    at_start = truck_position_at(route, timeline, DEPARTURE, DEPARTURE)
    assert (at_start.position, at_start.arrived) == (START, False)

    later = truck_position_at(route, timeline, DEPARTURE, DEPARTURE + timedelta(hours=30))
    assert (later.position, later.distance_from_start_miles, later.arrived) == (END, 100.0, True)


def test_truck_position_across_daylight_saving_change() -> None:
    departure = datetime(2026, 3, 8, 0, 0, tzinfo=CHICAGO)
    route = _route(duration_seconds=4 * 3600.0)
    # 03:00 CDT is only 2 real hours after 00:00 CST; wall-clock subtraction would say 3.
    position = truck_position_at(
        route, build_timeline(route), departure, datetime(2026, 3, 8, 3, 0, tzinfo=CHICAGO)
    )
    assert position.distance_from_start_miles == pytest.approx(50.0)


def test_truck_position_before_departure_is_rejected() -> None:
    route = _route()
    with pytest.raises(DomainError, match="before departure"):
        truck_position_at(route, build_timeline(route), DEPARTURE, DEPARTURE - timedelta(minutes=1))


def test_truck_position_needs_aware_times() -> None:
    route = _route()
    with pytest.raises(DomainError, match="timezone-aware"):
        truck_position_at(route, build_timeline(route), DEPARTURE, datetime(2026, 12, 7, 9, 0))


# --- Driving limit ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("duration_seconds", "expected"),
    [(11 * 3600.0, False), (11 * 3600.0 + 1, True), (3600.0, False)],
)
def test_exceeds_eleven_hour_driving_limit(duration_seconds: float, expected: bool) -> None:
    assert exceeds_driving_limit(_route(duration_seconds=duration_seconds)) is expected
