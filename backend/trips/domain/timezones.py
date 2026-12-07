"""Time zones, the US-only rule, and departure-time validation.

ASSESSMENT REQUIREMENT: the departure time carries an explicit UTC offset (spec v1.0
§10) and must be within -15 minutes / +7 days of now (spec v1.1 §G).

IMPLEMENTATION DECISIONS (2026-12-07): the departure time is entered in the
origin's local time zone, and only US places are supported.

Time zones come from ``timezonefinder`` (offline polygons, no network call). On a
time-zone border its answer is taken as is.
"""

import functools
import importlib.resources
from dataclasses import dataclass
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from timezonefinder import TimezoneFinder

from trips.domain.errors import DomainError
from trips.domain.models import LatLon

MAX_DEPARTURE_IN_PAST = timedelta(minutes=15)
MAX_DEPARTURE_AHEAD = timedelta(days=7)


@dataclass(frozen=True, slots=True)
class _Box:
    name: str
    min_lat: float
    max_lat: float
    min_lon: float
    max_lon: float

    def contains(self, point: LatLon) -> bool:
        return (
            self.min_lat <= point.lat <= self.max_lat and self.min_lon <= point.lon <= self.max_lon
        )


# IMPLEMENTATION DECISION: approximate US bounding boxes, padded by about 0.1-0.3°.
# They are only a coarse first filter: the time-zone test below rejects Canadian and
# Mexican points inside them (Toronto lies inside the contiguous box). Alaska's
# Aleutian islands west of 180° are left out. Territories are out of scope.
US_BOUNDING_BOXES = (
    _Box("contiguous US", 24.3, 49.5, -125.0, -66.8),
    _Box("Alaska", 51.0, 71.6, -180.0, -129.9),
    _Box("Hawaii", 18.8, 22.4, -160.6, -154.7),
)


@functools.cache
def us_time_zones() -> frozenset[str]:
    """The IANA zones of the United States, from the tz database's ``zone.tab``."""
    zone_tab = importlib.resources.files("tzdata").joinpath("zoneinfo", "zone.tab")
    zones = frozenset(
        fields[2]
        for line in zone_tab.read_text(encoding="utf-8").splitlines()
        if not line.startswith("#") and (fields := line.split("\t"))[0] == "US"
    )
    if not zones:
        raise RuntimeError("the tz database lists no US time zones")
    return zones


@functools.cache
def _finder() -> TimezoneFinder:
    """Built once per process (it loads the time-zone polygons, about 0.3 s)."""
    return TimezoneFinder()


def resolve_timezone(point: LatLon) -> str | None:
    """The IANA time zone at ``point``, or ``None`` if the library has none."""
    return _finder().timezone_at(lng=point.lon, lat=point.lat)


def us_timezone_at(point: LatLon) -> str | None:
    """The point's time zone if the point is in the US, otherwise ``None``.

    IMPLEMENTATION DECISION: a point is in the US when it lies inside one of the US
    bounding boxes and its time zone is a US zone. Both tests are needed: the boxes
    alone accept Toronto, and the zone alone cannot tell a US point from a point
    at sea that happens to resolve to a US zone.
    """
    if not any(box.contains(point) for box in US_BOUNDING_BOXES):
        return None
    zone = resolve_timezone(point)
    return zone if zone in us_time_zones() else None


def validate_departure(departure: datetime, origin_timezone: str, now: datetime) -> None:
    """Reject departure times the analysis cannot use. Raises ``DomainError``.

    Rules:
    * The time must carry an explicit UTC offset (spec v1.0 §10).
    * The offset must be the origin zone's offset at that instant. This catches a
      wrong daylight-saving offset, and it also rejects local times that do not exist
      (for example 02:30 on the spring-forward night): no offset makes such a time
      match the zone. The frontend builds the offset from the origin's time zone
      and must tell the user when the chosen local time does not exist.
    * At most 15 minutes in the past and at most 7 days ahead, both limits included
      (spec v1.1 §G).
    """
    offset = departure.utcoffset() if departure.tzinfo is not None else None
    if offset is None:
        raise DomainError("Departure time must include a UTC offset, such as -06:00")
    try:
        zone = ZoneInfo(origin_timezone)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise DomainError(f"Unknown origin time zone: {origin_timezone!r}") from exc

    expected = departure.astimezone(zone).utcoffset()
    if expected is None or offset != expected:
        raise DomainError(
            "Departure offset does not match origin time zone "
            f"({origin_timezone}, {format_offset(expected or timedelta(0))})"
        )
    if now.tzinfo is None or now.utcoffset() is None:
        raise DomainError("the current time must be timezone-aware")
    if departure < now - MAX_DEPARTURE_IN_PAST:
        raise DomainError("Departure time must not be more than 15 minutes in the past")
    if departure > now + MAX_DEPARTURE_AHEAD:
        raise DomainError("Departure time must be within the next 7 days")


def format_offset(offset: timedelta) -> str:
    """A UTC offset as ``±HH:MM``, for example ``-07:00``."""
    sign = "-" if offset < timedelta(0) else "+"
    hours, remainder = divmod(abs(offset), timedelta(hours=1))
    return f"{sign}{hours:02d}:{remainder // timedelta(minutes=1):02d}"
