"""Tests for trips.domain.timezones (DEV-19)."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from trips.domain.errors import DomainError
from trips.domain.models import LatLon
from trips.domain.timezones import (
    format_offset,
    resolve_timezone,
    us_time_zones,
    us_timezone_at,
    validate_departure,
)

CST = timezone(timedelta(hours=-6))
CDT = timezone(timedelta(hours=-5))
MST = timezone(timedelta(hours=-7))
NOW = datetime(2026, 12, 7, 14, 0, tzinfo=UTC)


# --- Time zones and the US check -------------------------------------------------------


@pytest.mark.parametrize(
    ("point", "zone"),
    [
        (LatLon(41.8781, -87.6298), "America/Chicago"),
        (LatLon(39.7392, -104.9903), "America/Denver"),
        (LatLon(33.4484, -112.074), "America/Phoenix"),
        (LatLon(42.3314, -83.0458), "America/Detroit"),
        (LatLon(61.2181, -149.9003), "America/Anchorage"),
        (LatLon(21.3069, -157.8583), "Pacific/Honolulu"),
    ],
)
def test_us_points_resolve_to_their_zone(point: LatLon, zone: str) -> None:
    assert resolve_timezone(point) == zone
    assert us_timezone_at(point) == zone


@pytest.mark.parametrize(
    "point",
    [
        LatLon(43.6532, -79.3832),  # Toronto: inside the contiguous box, Canadian zone
        LatLon(42.3149, -83.0364),  # Windsor, ON, across the river from Detroit
        LatLon(49.2827, -123.1207),  # Vancouver
        LatLon(32.5149, -117.0382),  # Tijuana
        LatLon(19.4326, -99.1332),  # Mexico City: outside every box
        LatLon(35.0, -140.0),  # Pacific Ocean
        LatLon(51.5074, -0.1278),  # London
    ],
    ids=["toronto", "windsor", "vancouver", "tijuana", "mexico-city", "pacific", "london"],
)
def test_points_outside_the_us_are_rejected(point: LatLon) -> None:
    assert us_timezone_at(point) is None


def test_aleutians_west_of_180_degrees_are_outside_the_boxes() -> None:
    # Documented approximation: Attu Island is in the US and in a US zone, but it
    # lies west of 180° (positive longitude), outside the Alaska box. Adak is inside.
    attu, adak = LatLon(52.9333, 173.1833), LatLon(51.88, -176.658)
    assert resolve_timezone(attu) == "America/Adak"
    assert us_timezone_at(attu) is None
    assert us_timezone_at(adak) == "America/Adak"


def test_us_zones_come_from_the_tz_database() -> None:
    zones = us_time_zones()
    assert {"America/Chicago", "America/Denver", "America/Phoenix", "Pacific/Honolulu"} <= zones
    assert "America/Toronto" not in zones and "America/Tijuana" not in zones
    assert len(zones) >= 25


# --- Departure validation ----------------------------------------------------------------


def test_wrong_offset_for_a_denver_origin_in_december() -> None:
    departure = datetime(2026, 12, 8, 8, 0, tzinfo=CDT)  # Denver is -07:00 in December
    with pytest.raises(
        DomainError,
        match=r"^Departure offset does not match origin time zone \(America/Denver, -07:00\)$",
    ):
        validate_departure(departure, "America/Denver", NOW)


def test_matching_offset_is_accepted() -> None:
    validate_departure(datetime(2026, 12, 8, 8, 0, tzinfo=MST), "America/Denver", NOW)


def test_offset_is_checked_at_the_departure_instant_not_now() -> None:
    # Chicago is -05:00 in June although "now" is in December.
    june = datetime(2027, 6, 1, 8, 0, tzinfo=CDT)
    validate_departure(june, "America/Chicago", june - timedelta(days=1))
    with pytest.raises(DomainError, match="-05:00"):
        validate_departure(june.replace(tzinfo=CST), "America/Chicago", june)


def test_naive_departure_is_rejected() -> None:
    with pytest.raises(DomainError, match="must include a UTC offset"):
        validate_departure(datetime(2026, 12, 8, 8, 0), "America/Chicago", NOW)


@pytest.mark.parametrize(
    ("delta", "accepted"),
    [
        (-timedelta(minutes=15), True),
        (-timedelta(minutes=16), False),
        (-timedelta(minutes=15, seconds=1), False),
        (timedelta(0), True),
        (timedelta(days=7), True),
        (timedelta(days=7, minutes=1), False),
        (timedelta(days=7, seconds=1), False),
    ],
)
def test_departure_window_boundaries(delta: timedelta, accepted: bool) -> None:
    departure = (NOW + delta).astimezone(CST)
    if accepted:
        validate_departure(departure, "America/Chicago", NOW)
    else:
        with pytest.raises(DomainError, match="15 minutes in the past|within the next 7 days"):
            validate_departure(departure, "America/Chicago", NOW)


@pytest.mark.parametrize("offset", [CST, CDT])
def test_local_time_skipped_by_spring_forward_is_rejected(offset: timezone) -> None:
    # 2027-03-14 02:30 does not exist in Chicago (clocks jump from 02:00 to 03:00).
    departure = datetime(2027, 3, 14, 2, 30, tzinfo=offset)
    with pytest.raises(DomainError, match="does not match origin time zone"):
        validate_departure(departure, "America/Chicago", departure - timedelta(hours=12))


@pytest.mark.parametrize("offset", [CDT, CST])
def test_repeated_local_time_at_fall_back_is_accepted_with_either_offset(offset: timezone) -> None:
    # 2027-11-07 01:30 happens twice in Chicago: first at -05:00, then at -06:00.
    departure = datetime(2027, 11, 7, 1, 30, tzinfo=offset)
    validate_departure(departure, "America/Chicago", departure - timedelta(hours=12))


def test_zone_without_daylight_saving() -> None:
    summer = datetime(2027, 7, 1, 8, 0, tzinfo=MST)  # Phoenix stays at -07:00
    validate_departure(summer, "America/Phoenix", summer)


@pytest.mark.parametrize("zone", ["Mars/Olympus_Mons", "", "../etc/passwd"])
def test_unknown_origin_zone_is_rejected(zone: str) -> None:
    with pytest.raises(DomainError, match="Unknown origin time zone"):
        validate_departure(datetime(2026, 12, 8, 8, 0, tzinfo=CST), zone, NOW)


def test_naive_now_is_a_programming_error() -> None:
    with pytest.raises(DomainError, match="current time"):
        validate_departure(
            datetime(2026, 12, 8, 8, 0, tzinfo=CST), "America/Chicago", NOW.replace(tzinfo=None)
        )


@pytest.mark.parametrize(
    ("offset", "text"),
    [
        (timedelta(hours=-7), "-07:00"),
        (timedelta(hours=5, minutes=30), "+05:30"),
        (timedelta(hours=-3, minutes=-30), "-03:30"),
        (timedelta(0), "+00:00"),
    ],
)
def test_format_offset(offset: timedelta, text: str) -> None:
    assert format_offset(offset) == text
