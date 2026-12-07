"""Core domain types for weather-aware route analysis.

All types are immutable and carry their unit in the field name (``_miles``,
``_seconds``, ``_mph``, ``_in_per_hr``) so a value can never be read in the wrong unit.
Construction validates the invariants every later calculation relies on.
"""

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import IntEnum, StrEnum
from itertools import pairwise

from trips.domain.errors import DomainError


@dataclass(frozen=True, slots=True)
class LatLon:
    """A WGS84 position in decimal degrees."""

    lat: float
    lon: float

    def __post_init__(self) -> None:
        if not (math.isfinite(self.lat) and -90.0 <= self.lat <= 90.0):
            raise DomainError(f"latitude must be within [-90, 90], got {self.lat}")
        if not (math.isfinite(self.lon) and -180.0 <= self.lon <= 180.0):
            raise DomainError(f"longitude must be within [-180, 180], got {self.lon}")


@dataclass(frozen=True, slots=True)
class RouteGeometry:
    """A route's road shape with the distance from the start to every vertex.

    ``cumulative_miles[i]`` is the distance along the road from the first vertex to
    ``coordinates[i]``. Build instances with ``trips.domain.geo.build_route_geometry``,
    which measures the polyline and scales it to the provider's reported distance.
    """

    coordinates: tuple[LatLon, ...]
    cumulative_miles: tuple[float, ...]

    def __post_init__(self) -> None:
        if len(self.coordinates) < 2:
            raise DomainError("route geometry needs at least 2 points")
        if len(self.cumulative_miles) != len(self.coordinates):
            raise DomainError("route geometry needs one cumulative distance per point")
        if self.cumulative_miles[0] != 0.0:
            raise DomainError("route geometry cumulative distances must start at 0")
        if any(b < a for a, b in pairwise(self.cumulative_miles)):
            raise DomainError("route geometry cumulative distances must never decrease")
        if not (math.isfinite(self.total_miles) and self.total_miles > 0.0):
            raise DomainError("route geometry must have a positive, finite length")

    @property
    def total_miles(self) -> float:
        return self.cumulative_miles[-1]


class RouteSource(StrEnum):
    """Where a route came from (spec v1.0 §4)."""

    PROVIDER = "provider"
    VIA_POINT_ALTERNATIVE = "via_point_alternative"
    # Recorded responses replayed for local development only (spec v1.0 §16).
    DEV_FIXTURE = "dev_fixture"


@dataclass(frozen=True, slots=True)
class Place:
    """A US place the user can pick as origin or destination (spec v1.0 §4).

    ``label`` is what the user sees, such as "Springfield, MO"; ``state_code`` is the
    two-letter US state, so places with the same name can be told apart.
    """

    label: str
    state_code: str
    position: LatLon

    def __post_init__(self) -> None:
        if not self.label.strip():
            raise DomainError("place label must not be empty")
        if not re.fullmatch("[A-Z]{2}", self.state_code):
            raise DomainError(f"state_code must be two capital letters, got {self.state_code!r}")


@dataclass(frozen=True, slots=True)
class RouteSection:
    """A consecutive stretch of a route with its own driving time (used for ETAs)."""

    distance_miles: float
    duration_seconds: float

    def __post_init__(self) -> None:
        _require_non_negative("section distance_miles", self.distance_miles)
        _require_non_negative("section duration_seconds", self.duration_seconds)


@dataclass(frozen=True, slots=True)
class Route:
    """One candidate route between origin and destination.

    IMPLEMENTATION DECISION: the provider's reported ``distance_miles`` is the
    authority for the route's length. The geometry must already be scaled to it
    (``build_route_geometry`` does this), so checkpoint positions and segment miles
    add up to the distance the provider reports and the UI displays.
    """

    route_id: str
    geometry: RouteGeometry
    distance_miles: float
    duration_seconds: float
    source: RouteSource
    sections: tuple[RouteSection, ...] = ()

    def __post_init__(self) -> None:
        if not self.route_id:
            raise DomainError("route_id must not be empty")
        _require_positive("route distance_miles", self.distance_miles)
        _require_positive("route duration_seconds", self.duration_seconds)
        if not math.isclose(self.geometry.total_miles, self.distance_miles, rel_tol=1e-9):
            raise DomainError(
                f"route geometry length ({self.geometry.total_miles} mi) must equal the "
                f"provider distance ({self.distance_miles} mi); use build_route_geometry"
            )


@dataclass(frozen=True, slots=True)
class Checkpoint:
    """A weather sampling point along a route (spec v1.0 §5, v1.1 §E).

    Distances are ``Decimal`` so each checkpoint's ``segment_miles`` (the stretch of
    road it represents) add up exactly to the route distance.
    """

    sequence: int
    checkpoint_id: str
    distance_from_start_miles: Decimal
    route_pct: float
    position: LatLon
    segment_miles: Decimal
    is_endpoint: bool

    def __post_init__(self) -> None:
        if self.sequence < 0:
            raise DomainError(f"checkpoint sequence must be >= 0, got {self.sequence}")
        if not self.checkpoint_id:
            raise DomainError("checkpoint_id must not be empty")
        if not (self.distance_from_start_miles.is_finite() and self.distance_from_start_miles >= 0):
            raise DomainError(
                f"checkpoint distance must be >= 0, got {self.distance_from_start_miles}"
            )
        if not (self.segment_miles.is_finite() and self.segment_miles >= 0):
            raise DomainError(f"checkpoint segment_miles must be >= 0, got {self.segment_miles}")
        if not (math.isfinite(self.route_pct) and 0.0 <= self.route_pct <= 100.0):
            raise DomainError(f"checkpoint route_pct must be within [0, 100], got {self.route_pct}")


@dataclass(frozen=True, slots=True)
class WeatherSample:
    """Forecast values selected for a truck's ETA at one place.

    ``None`` means the provider returned no value. Values are kept exactly as
    received; the risk rules decide which values are usable (negative or NaN values
    count as unknown there), so no validation happens here.
    """

    wind_speed_mph: float | None
    rain_in_per_hr: float | None
    showers_in_per_hr: float | None
    snowfall_in_per_hr: float | None
    # Display only (spec v1.1 §F): gusts are not part of the assessment's risk rules.
    wind_gusts_mph: float | None = None


@dataclass(frozen=True, slots=True)
class HourlyForecast:
    """Hourly forecast for one location.

    Entry ``i`` of every series is stamped ``first_hour_utc + i hours``. Wind is the
    value at that moment; rain, showers and snowfall are totals for the hour ending
    at the stamp (Open-Meteo's "preceding hour sum"), i.e. inches per hour. Gusts
    are the maximum over the hour ending at the stamp and are for display only; an
    empty gusts series means they were not fetched. ``None`` means the provider has
    no value for that hour.
    """

    first_hour_utc: datetime
    wind_speed_mph: tuple[float | None, ...]
    rain_in_per_hr: tuple[float | None, ...]
    showers_in_per_hr: tuple[float | None, ...]
    snowfall_in_per_hr: tuple[float | None, ...]
    wind_gusts_mph: tuple[float | None, ...] = ()

    def __post_init__(self) -> None:
        start = self.first_hour_utc
        if start.utcoffset() != timedelta(0):
            raise DomainError("forecast first_hour_utc must be a timezone-aware UTC time")
        if (start.minute, start.second, start.microsecond) != (0, 0, 0):
            raise DomainError("forecast first_hour_utc must be on the hour")
        lengths = {
            len(self.wind_speed_mph),
            len(self.rain_in_per_hr),
            len(self.showers_in_per_hr),
            len(self.snowfall_in_per_hr),
        }
        if len(lengths) != 1 or 0 in lengths:
            raise DomainError("forecast series must be non-empty and of equal length")
        if self.wind_gusts_mph and len(self.wind_gusts_mph) != len(self.wind_speed_mph):
            raise DomainError("forecast gusts must be empty or as long as the other series")

    @property
    def hour_count(self) -> int:
        return len(self.wind_speed_mph)

    def index_of(self, hour_utc: datetime) -> int | None:
        """Position of an on-the-hour time in the series, or ``None`` if not covered."""
        offset_hours, remainder = divmod(hour_utc - self.first_hour_utc, timedelta(hours=1))
        if remainder or not 0 <= offset_hours < self.hour_count:
            return None
        return int(offset_hours)


class RiskLevel(IntEnum):
    """ASSESSMENT REQUIREMENT: the five risk levels, ordered, with scores 0-4.

    The integer value is the score used for averaging. "Unknown" (missing weather) is
    deliberately not a member: it has no score and must never be compared with or
    counted as a real level, so callers represent it as ``None``.
    """

    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def score(self) -> int:
        return int(self.value)

    @property
    def label(self) -> str:
        return _RISK_LABELS[self]


_RISK_LABELS = {
    RiskLevel.LOW: "Low",
    RiskLevel.MODERATE: "Moderate",
    RiskLevel.HIGH: "High",
    RiskLevel.SEVERE: "Severe",
    RiskLevel.NO_TRAVEL: "No Travel",
}


def _require_positive(name: str, value: float) -> None:
    if not (math.isfinite(value) and value > 0.0):
        raise DomainError(f"{name} must be positive and finite, got {value}")


def _require_non_negative(name: str, value: float) -> None:
    if not (math.isfinite(value) and value >= 0.0):
        raise DomainError(f"{name} must be non-negative and finite, got {value}")
