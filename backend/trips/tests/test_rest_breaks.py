"""Tests for the optional rest breaks in trips.domain.eta (DEV-28)."""

from datetime import timedelta

import pytest

from trips.domain.errors import DomainError
from trips.domain.eta import (
    DrivingTimeline,
    EtaMethod,
    RestKind,
    RestStop,
    build_timeline,
    estimate_eta,
    rest_schedule,
    truck_position_at,
    with_rest_stops,
)
from trips.domain.models import RouteSection
from trips.tests.test_eta import DEPARTURE, _route

HOUR = 3600.0
BREAK, REST = RestKind.BREAK, RestKind.REST

# 12 h at a steady 50 mph: 600 miles, the issue's example.
TWELVE_HOURS = _route(distance_miles=600.0, duration_seconds=12 * HOUR)


def _hours(hours: float) -> timedelta:
    return timedelta(seconds=round(hours * HOUR))


# --- The schedule -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("driving_hours", "expected"),
    [
        (0.0, ()),
        (5.0, ()),
        (8.0, ()),  # arrives as the break would start: none needed
        (8.01, ((BREAK, 8 * HOUR),)),
        (11.0, ((BREAK, 8 * HOUR),)),  # arrives at the 11-hour limit: no rest
        (12.0, ((BREAK, 8 * HOUR), (REST, 11 * HOUR))),
        (19.0, ((BREAK, 8 * HOUR), (REST, 11 * HOUR))),
        (20.0, ((BREAK, 8 * HOUR), (REST, 11 * HOUR), (BREAK, 19 * HOUR))),
        (
            23.0,
            ((BREAK, 8 * HOUR), (REST, 11 * HOUR), (BREAK, 19 * HOUR), (REST, 22 * HOUR)),
        ),
    ],
)
def test_the_cycle_is_a_break_after_8_hours_and_a_rest_after_11(
    driving_hours: float, expected: tuple[tuple[RestKind, float], ...]
) -> None:
    assert rest_schedule(driving_hours * HOUR) == expected


def test_a_negative_driving_time_is_rejected() -> None:
    with pytest.raises(DomainError):
        rest_schedule(-1.0)


# --- ETAs with stops (the issue's acceptance criteria) ----------------------------------


def test_a_12_hour_drive_arrives_after_12_h_plus_30_min_plus_10_h() -> None:
    timeline, _ = with_rest_stops(build_timeline(TWELVE_HOURS))
    arrival = estimate_eta(timeline, DEPARTURE, 600.0)
    assert arrival == DEPARTURE + _hours(12 + 0.5 + 10)


@pytest.mark.parametrize("miles", [0.0, 50.0, 200.0, 399.0, 400.0])
def test_checkpoints_reached_within_8_hours_keep_their_eta(miles: float) -> None:
    plain = build_timeline(TWELVE_HOURS)
    with_stops, _ = with_rest_stops(plain)
    assert estimate_eta(with_stops, DEPARTURE, miles) == estimate_eta(plain, DEPARTURE, miles)


@pytest.mark.parametrize(
    ("miles", "hours_after_departure"),
    [
        (400.0, 8.0),  # reached as the break starts: its ETA is before the break
        (450.0, 9.5),  # 9 h of driving + the break
        (550.0, 11.5),  # reached as the rest starts
        (575.0, 22.0),  # 11.5 h of driving + the break + the rest
    ],
)
def test_checkpoints_after_a_stop_are_later_by_its_length(
    miles: float, hours_after_departure: float
) -> None:
    timeline, _ = with_rest_stops(build_timeline(TWELVE_HOURS))
    assert estimate_eta(timeline, DEPARTURE, miles) == DEPARTURE + _hours(hours_after_departure)


def test_the_stops_say_where_when_and_how_long() -> None:
    _, stops = with_rest_stops(build_timeline(TWELVE_HOURS))
    assert stops == (
        RestStop(BREAK, 400.0, 8 * HOUR, 30 * 60),
        RestStop(REST, 550.0, 11.5 * HOUR, 10 * HOUR),
    )


def test_a_drive_without_stops_keeps_its_timeline() -> None:
    plain = build_timeline(_route(distance_miles=400.0, duration_seconds=8 * HOUR))
    assert with_rest_stops(plain) == (plain, ())


def test_a_long_trip_repeats_the_cycle() -> None:
    # 45 h of driving: a break and a rest in each of 4 shifts, then 1 h to go.
    route = _route(distance_miles=2250.0, duration_seconds=45 * HOUR)
    timeline, stops = with_rest_stops(build_timeline(route))
    assert [s.kind for s in stops] == [BREAK, REST] * 4
    assert estimate_eta(timeline, DEPARTURE, 2250.0) == DEPARTURE + _hours(45 + 4 * 10.5)


# --- Provider sections ------------------------------------------------------------------


def test_stops_inside_and_at_the_edge_of_provider_sections() -> None:
    # 8 h at 40 mph, then 4 h at 60 mph: the break falls on the section boundary,
    # the rest inside the second section.
    route = _route(
        distance_miles=560.0,
        duration_seconds=12 * HOUR,
        sections=(RouteSection(320.0, 8 * HOUR), RouteSection(240.0, 4 * HOUR)),
    )
    timeline, stops = with_rest_stops(build_timeline(route))
    assert timeline.method is EtaMethod.PROVIDER_SECTIONS
    assert stops == (
        RestStop(BREAK, 320.0, 8 * HOUR, 30 * 60),
        RestStop(REST, 500.0, 11.5 * HOUR, 10 * HOUR),
    )
    # No duplicate entry where the break meets the section boundary.
    assert timeline == DrivingTimeline(
        EtaMethod.PROVIDER_SECTIONS,
        (0.0, 320.0, 320.0, 500.0, 500.0, 560.0),
        (0.0, 8 * HOUR, 8.5 * HOUR, 11.5 * HOUR, 21.5 * HOUR, 22.5 * HOUR),
    )


# --- Truck markers ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("hours_after_departure", "miles", "arrived"),
    [
        (4.0, 200.0, False),
        (8.0, 400.0, False),
        (8.25, 400.0, False),  # parked for the break
        (8.5, 400.0, False),
        (11.5, 550.0, False),
        (16.0, 550.0, False),  # parked for the rest
        (21.5, 550.0, False),
        (22.0, 575.0, False),
        (22.5, 600.0, True),
    ],
)
def test_the_truck_stays_put_during_a_stop(
    hours_after_departure: float, miles: float, arrived: bool
) -> None:
    timeline, _ = with_rest_stops(build_timeline(TWELVE_HOURS))
    at = DEPARTURE + _hours(hours_after_departure)
    position = truck_position_at(TWELVE_HOURS, timeline, DEPARTURE, at)
    assert position.distance_from_start_miles == pytest.approx(miles)
    assert position.arrived is arrived
