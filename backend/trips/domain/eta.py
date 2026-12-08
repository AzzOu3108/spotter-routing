"""Arrival times along a route and the truck's position at a given time.

All time arithmetic happens in UTC; results are converted back to the departure's
time zone for display, so a daylight-saving change mid-trip cannot shift an ETA.
"""

import logging
import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from itertools import accumulate, pairwise

from trips.domain.errors import DomainError
from trips.domain.geo import point_at_distance
from trips.domain.models import LatLon, Route

logger = logging.getLogger(__name__)

# FMCSA hours-of-service limit for property-carrying drivers (spec v1.1 §H).
MAX_DRIVING_HOURS = 11

# Section totals further than this from the route totals are logged before rescaling.
_SECTION_MISMATCH_TOLERANCE = 0.01


class EtaMethod(StrEnum):
    """How arrival times were estimated (reported to the client, spec v1.0 §5)."""

    PROVIDER_SECTIONS = "provider_sections"
    DISTANCE_WEIGHTED = "distance_weighted"


@dataclass(frozen=True, slots=True)
class DrivingTimeline:
    """Cumulative time since departure against cumulative distance along one route.

    Between two entries the truck is assumed to move at constant speed, so a
    timeline with only the start and the end is the distance-weighted fallback. A
    stretch of zero distance is a stop (see ``with_rest_stops``).
    """

    method: EtaMethod
    cumulative_miles: tuple[float, ...]
    cumulative_seconds: tuple[float, ...]

    def __post_init__(self) -> None:
        if len(self.cumulative_miles) < 2 or len(self.cumulative_miles) != len(
            self.cumulative_seconds
        ):
            raise DomainError("a driving timeline needs at least 2 matching entries")
        for name, values in (
            ("miles", self.cumulative_miles),
            ("seconds", self.cumulative_seconds),
        ):
            if values[0] != 0.0 or any(b < a for a, b in pairwise(values)):
                raise DomainError(f"timeline {name} must start at 0 and never decrease")
        if self.total_miles <= 0.0 or self.total_seconds <= 0.0:
            raise DomainError("a driving timeline must have positive distance and duration")

    @property
    def total_miles(self) -> float:
        return self.cumulative_miles[-1]

    @property
    def total_seconds(self) -> float:
        return self.cumulative_seconds[-1]

    def elapsed_seconds_at(self, distance_miles: float) -> float:
        """Driving time until the truck first reaches ``distance_miles``."""
        _require_non_negative("distance", distance_miles)
        miles, seconds = self.cumulative_miles, self.cumulative_seconds
        if distance_miles >= self.total_miles:
            return self.total_seconds
        i = bisect_left(miles, distance_miles)
        if miles[i] == distance_miles:
            return seconds[i]
        # miles[i - 1] < distance < miles[i]: a stretch of positive length.
        fraction = (distance_miles - miles[i - 1]) / (miles[i] - miles[i - 1])
        return seconds[i - 1] + fraction * (seconds[i] - seconds[i - 1])

    def distance_at(self, elapsed_seconds: float) -> float:
        """Distance covered after ``elapsed_seconds`` of driving (the inverse)."""
        _require_non_negative("elapsed time", elapsed_seconds)
        miles, seconds = self.cumulative_miles, self.cumulative_seconds
        if elapsed_seconds >= self.total_seconds:
            return self.total_miles
        i = bisect_right(seconds, elapsed_seconds)
        # seconds[i - 1] <= elapsed < seconds[i]: a stretch of positive duration.
        fraction = (elapsed_seconds - seconds[i - 1]) / (seconds[i] - seconds[i - 1])
        return miles[i - 1] + fraction * (miles[i] - miles[i - 1])


@dataclass(frozen=True, slots=True)
class TruckPosition:
    position: LatLon
    distance_from_start_miles: float
    arrived: bool


def build_timeline(route: Route) -> DrivingTimeline:
    """Driving timeline for a route, from provider sections when available.

    Preferred (spec v1.0 §5): the provider's per-section distances and durations,
    which capture slow and fast stretches. The sections are rescaled to the route's
    total distance and duration, so the ETA at the destination is exactly the
    provider's travel time even if the section figures are rounded.

    Fallback (spec v1.0 §5): without usable sections, the timeline is a straight line
    from (0, 0) to (distance, duration), i.e. elapsed = duration x d / distance.
    This is an approximation (it assumes constant speed) and is reported as
    ``distance_weighted``.

    IMPLEMENTATION DECISION (spec v1.1 §H): continuous driving, no rest breaks. The
    optional rest-break mode adds them with ``with_rest_stops`` (DEV-28).
    """
    total_miles, total_seconds = route.distance_miles, route.duration_seconds
    section_miles = sum(s.distance_miles for s in route.sections)
    section_seconds = sum(s.duration_seconds for s in route.sections)
    if section_miles <= 0.0 or section_seconds <= 0.0:
        return DrivingTimeline(
            method=EtaMethod.DISTANCE_WEIGHTED,
            cumulative_miles=(0.0, total_miles),
            cumulative_seconds=(0.0, total_seconds),
        )

    mile_scale = total_miles / section_miles
    second_scale = total_seconds / section_seconds
    if max(abs(mile_scale - 1.0), abs(second_scale - 1.0)) > _SECTION_MISMATCH_TOLERANCE:
        logger.warning(
            "route %s sections differ from its totals (distance x%.4f, duration x%.4f); rescaling",
            route.route_id,
            mile_scale,
            second_scale,
        )
    miles = _scaled_cumulative([s.distance_miles for s in route.sections], mile_scale, total_miles)
    seconds = _scaled_cumulative(
        [s.duration_seconds for s in route.sections], second_scale, total_seconds
    )
    return DrivingTimeline(EtaMethod.PROVIDER_SECTIONS, miles, seconds)


def estimate_eta(timeline: DrivingTimeline, departure: datetime, distance_miles: float) -> datetime:
    """Arrival time at ``distance_miles``, in the departure's time zone.

    ASSESSMENT REQUIREMENT: weather is read at the truck's estimated arrival time at
    each checkpoint. Elapsed time is rounded to whole seconds so the ETA is stable
    against floating-point noise.
    """
    _require_aware("departure time", departure)
    elapsed = math.floor(timeline.elapsed_seconds_at(distance_miles) + 0.5)
    arrival_utc = departure.astimezone(UTC) + timedelta(seconds=elapsed)
    return arrival_utc.astimezone(departure.tzinfo)


def truck_position_at(
    route: Route, timeline: DrivingTimeline, departure: datetime, at: datetime
) -> TruckPosition:
    """Where the truck is at time ``at`` (for the forecast-slider truck markers)."""
    _require_aware("departure time", departure)
    _require_aware("position time", at)
    # Subtract in UTC: Python subtracts two datetimes sharing a tzinfo as wall-clock
    # times, which is wrong across a daylight-saving change.
    elapsed = (at.astimezone(UTC) - departure.astimezone(UTC)).total_seconds()
    if elapsed < 0:
        raise DomainError("truck position requested before departure")
    distance = timeline.distance_at(elapsed)
    return TruckPosition(
        position=point_at_distance(route.geometry, distance),
        distance_from_start_miles=distance,
        arrived=elapsed >= timeline.total_seconds,
    )


def exceeds_driving_limit(route: Route) -> bool:
    """True when the route needs more than 11 hours of driving.

    IMPLEMENTATION DECISION (spec v1.1 §H): by default ETAs assume continuous
    driving; routes over the FMCSA 11-hour driving limit get a notice in the UI.
    """
    return route.duration_seconds > MAX_DRIVING_HOURS * 3600


class RestKind(StrEnum):
    BREAK = "break"
    REST = "rest"


# IMPLEMENTATION DECISION (DEV-28, spec v1.1 §H): an approximation of the FMCSA
# hours-of-service rules for the optional "Include rest breaks" mode. A 30-minute
# break after 8 hours of driving, a 10-hour rest after 11, then the cycle restarts.
# The 14-hour on-duty window and the 60/70-hour weekly limits are not modelled.
BREAK_AFTER_DRIVING_SECONDS = 8 * 3600
BREAK_SECONDS = 30 * 60
REST_AFTER_DRIVING_SECONDS = MAX_DRIVING_HOURS * 3600
REST_SECONDS = 10 * 3600


@dataclass(frozen=True, slots=True)
class RestStop:
    """A stop the truck makes on the way: where, when (after departure) and how long."""

    kind: RestKind
    distance_from_start_miles: float
    starts_after_seconds: float  # elapsed since departure, earlier stops included
    duration_seconds: float


def rest_schedule(driving_seconds: float) -> tuple[tuple[RestKind, float], ...]:
    """The stops a drive of ``driving_seconds`` needs, by driving time before each.

    A stop is only needed when driving goes on after it: a drive of exactly 8 hours
    arrives without a break, one of exactly 11 hours without the rest.
    """
    _require_non_negative("driving time", driving_seconds)
    schedule: list[tuple[RestKind, float]] = []
    shift_start = 0.0
    while True:
        for kind, after in (
            (RestKind.BREAK, BREAK_AFTER_DRIVING_SECONDS),
            (RestKind.REST, REST_AFTER_DRIVING_SECONDS),
        ):
            at = shift_start + after
            if at >= driving_seconds:
                return tuple(schedule)
            schedule.append((kind, at))
        shift_start += REST_AFTER_DRIVING_SECONDS


def with_rest_stops(timeline: DrivingTimeline) -> tuple[DrivingTimeline, tuple[RestStop, ...]]:
    """The timeline with the rest stops inserted, and the stops.

    Each stop is a stretch of zero distance, so the functions above need no change:
    a checkpoint at a stop's mile is reached before the stop, the truck stays put
    during it, and the arrival includes every stop. ``timeline`` must be a driving
    timeline without stops.
    """
    durations = {RestKind.BREAK: BREAK_SECONDS, RestKind.REST: REST_SECONDS}
    pending = list(rest_schedule(timeline.total_seconds))
    miles, seconds = timeline.cumulative_miles, timeline.cumulative_seconds
    out_miles, out_seconds = [0.0], [0.0]
    stops: list[RestStop] = []
    added = 0.0
    for i in range(1, len(miles)):
        while pending and pending[0][1] < seconds[i]:
            kind, at = pending.pop(0)
            # seconds[i - 1] <= at < seconds[i]: the stop falls in this stretch.
            fraction = (at - seconds[i - 1]) / (seconds[i] - seconds[i - 1])
            mile = miles[i - 1] + fraction * (miles[i] - miles[i - 1])
            if at > seconds[i - 1]:
                out_miles.append(mile)
                out_seconds.append(at + added)
            stops.append(RestStop(kind, mile, at + added, durations[kind]))
            added += durations[kind]
            out_miles.append(mile)
            out_seconds.append(at + added)
        out_miles.append(miles[i])
        out_seconds.append(seconds[i] + added)
    return (
        DrivingTimeline(timeline.method, tuple(out_miles), tuple(out_seconds)),
        tuple(stops),
    )


def _scaled_cumulative(values: list[float], scale: float, total: float) -> tuple[float, ...]:
    """Running totals of ``values x scale`` from 0, ending exactly at ``total``."""
    running = [0.0, *accumulate(v * scale for v in values)]
    # min() keeps rounding from overshooting the total; the end is pinned exactly.
    return (*(min(r, total) for r in running[:-1]), total)


def _require_aware(name: str, value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise DomainError(f"{name} must be timezone-aware, got a naive datetime")


def _require_non_negative(name: str, value: float) -> None:
    if not (math.isfinite(value) and value >= 0.0):
        raise DomainError(f"{name} must be >= 0, got {value}")
