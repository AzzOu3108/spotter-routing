"""Extra routes through a sideways via-point, and the rules for accepting them.

ASSESSMENT REQUIREMENT: compare 3 route options. When the routing provider returns
fewer, spec v1.1 §A (IMPLEMENTATION DECISION) asks the same provider for real routes
forced through a point beside the fastest route. Nothing here invents a route: these
functions only choose the via-points and judge the routes the provider returns.

Filters (spec v1.1 §A): a candidate is kept only if it is at most 1.5x as long as
the fastest route, less than 80% of it runs along a route already kept, and it
stays in the US.
"""

import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum

from trips.domain.errors import DomainError
from trips.domain.geo import (
    EARTH_MEAN_RADIUS_KM,
    KM_PER_MILE,
    Side,
    bearing,
    haversine_miles,
    offset_point,
    point_at_distance,
)
from trips.domain.models import LatLon, Route
from trips.domain.timezones import us_timezone_at

# IMPLEMENTATION DECISION (live TomTom spike, Chicago -> Denver, 2026-12-07): 15% of
# the fastest route's length, the top of the spec's 10-15% range. At 10% and 12.5%
# the northern candidate was an 80%+ duplicate; at 15% both sides gave distinct routes.
VIA_OFFSET_SHARE = 0.15
# Spec v1.1 §A edge case: skip the search when 10% of the trip is under 2 km.
SHORT_TRIP_SHARE = 0.10
MIN_SIDE_STEP_KM = 2.0
MAX_LENGTH_RATIO = 1.5
MAX_OVERLAP_SHARE = 0.80
OVERLAP_TOLERANCE_KM = 1.0
OVERLAP_SAMPLE_SPACING_KM = 1.0
# The route a candidate is compared with is sampled more densely, so the 1 km test
# is accurate to about 125 m.
_REFERENCE_SPACING_KM = 0.25
US_CHECK_SPACING_KM = 25.0
_KM_PER_DEGREE = math.pi * EARTH_MEAN_RADIUS_KM / 180.0


class Rejection(StrEnum):
    """Why a via-point route was not kept."""

    TOO_LONG = "too_long"
    DUPLICATE = "duplicate"
    LEAVES_US = "leaves_us"


@dataclass(frozen=True, slots=True)
class ViaPoint:
    side: Side
    position: LatLon


def too_short_for_alternatives(fastest: Route) -> bool:
    """True when a sideways step of 10% of the trip would be under 2 km."""
    return fastest.distance_miles * KM_PER_MILE * SHORT_TRIP_SHARE < MIN_SIDE_STEP_KM


def via_points(fastest: Route, origin: LatLon, destination: LatLon) -> tuple[ViaPoint, ...]:
    """One via-point on each side of the fastest route, left first.

    The point is the fastest route's midpoint (by road distance), moved at a right
    angle to the overall origin -> destination bearing by 15% of the route length.
    """
    if too_short_for_alternatives(fastest):
        raise DomainError("the trip is too short to look for alternative routes")
    middle = point_at_distance(fastest.geometry, fastest.distance_miles / 2)
    heading = bearing(origin, destination)
    step_km = fastest.distance_miles * KM_PER_MILE * VIA_OFFSET_SHARE
    return tuple(ViaPoint(side, offset_point(middle, heading, step_km, side)) for side in Side)


def judge_alternative(candidate: Route, kept: Sequence[Route], fastest: Route) -> Rejection | None:
    """``None`` if the candidate is a useful extra route, otherwise why it is not."""
    if candidate.distance_miles > fastest.distance_miles * MAX_LENGTH_RATIO:
        return Rejection.TOO_LONG
    if any(overlap_share(candidate, route) >= MAX_OVERLAP_SHARE for route in kept):
        return Rejection.DUPLICATE
    if not stays_in_us(candidate):
        return Rejection.LEAVES_US
    return None


def overlap_share(candidate: Route, other: Route) -> float:
    """Share (0-1) of ``candidate``'s length that lies within 1 km of ``other``.

    The candidate is sampled every 1 km (ends included); a sample overlaps when a
    point of ``other``, sampled every 250 m, is within 1 km of it. Points of
    ``other`` are put in a lat/lon grid with cells at least 1 km wide, so each
    sample only looks at its own and the 8 neighbouring cells.
    """
    reference = _samples(other, _REFERENCE_SPACING_KM)
    probes = _samples(candidate, OVERLAP_SAMPLE_SPACING_KM)

    max_abs_lat = max(abs(p.lat) for p in (*reference, *probes))
    cell_lat = OVERLAP_TOLERANCE_KM / _KM_PER_DEGREE
    # A degree of longitude shrinks with latitude; size cells for the narrowest one.
    cell_lon = cell_lat / max(math.cos(math.radians(max_abs_lat)), 1e-6)

    grid: dict[tuple[int, int], list[LatLon]] = {}
    for point in reference:
        grid.setdefault(_cell(point, cell_lat, cell_lon), []).append(point)

    tolerance_miles = OVERLAP_TOLERANCE_KM / KM_PER_MILE
    near = sum(
        1
        for probe in probes
        if any(
            haversine_miles(probe, point) <= tolerance_miles
            for point in _neighbours(grid, _cell(probe, cell_lat, cell_lon))
        )
    )
    return near / len(probes)


def stays_in_us(route: Route) -> bool:
    """True when every point sampled every 25 km along the route is in the US.

    IMPLEMENTATION DECISION: sampling (not every vertex) keeps this to about 65
    time-zone lookups for a 1,000-mile route; a border crossing runs for far longer
    than 25 km, so it is still caught.
    """
    return all(us_timezone_at(point) is not None for point in _samples(route, US_CHECK_SPACING_KM))


def _samples(route: Route, spacing_km: float) -> list[LatLon]:
    """Points every ``spacing_km`` (or a little less) along the road, ends included."""
    total = route.distance_miles
    count = max(1, math.ceil(total * KM_PER_MILE / spacing_km))
    return [point_at_distance(route.geometry, total * k / count) for k in range(count + 1)]


def _cell(point: LatLon, cell_lat: float, cell_lon: float) -> tuple[int, int]:
    return math.floor(point.lat / cell_lat), math.floor(point.lon / cell_lon)


def _neighbours(
    grid: dict[tuple[int, int], list[LatLon]], cell: tuple[int, int]
) -> Iterator[LatLon]:
    row, column = cell
    for d_row in (-1, 0, 1):
        for d_column in (-1, 0, 1):
            yield from grid.get((row + d_row, column + d_column), ())
