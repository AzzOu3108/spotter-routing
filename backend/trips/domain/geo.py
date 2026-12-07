"""Geodesic helpers: distances, positions along a route, bearings and offsets.

IMPLEMENTATION DECISION (spec v1.0 §5): the Earth is modelled as a sphere with the
IUGG mean radius (6371.0088 km). Compared with the WGS84 ellipsoid this is within
about 0.3% for US city pairs, which is far below the uncertainty of the weather data
it feeds; it keeps the code pure Python with no geo library.

All formulas work on 3-D vectors or use ``sin``/``atan2`` of longitude differences,
so they would also be correct across the ±180° meridian, although the US-only scope
never produces such a route.
"""

import math
from bisect import bisect_right
from collections.abc import Sequence
from enum import StrEnum
from itertools import pairwise

from trips.domain.errors import DomainError
from trips.domain.models import LatLon, RouteGeometry

EARTH_MEAN_RADIUS_KM = 6371.0088
KM_PER_MILE = 1.609344
EARTH_MEAN_RADIUS_MILES = EARTH_MEAN_RADIUS_KM / KM_PER_MILE


class Side(StrEnum):
    """Side of the direction of travel."""

    LEFT = "left"
    RIGHT = "right"


def haversine_miles(a: LatLon, b: LatLon) -> float:
    """Great-circle distance between two points, in miles."""
    return _central_angle(a, b) * EARTH_MEAN_RADIUS_MILES


def cumulative_distances(coordinates: Sequence[LatLon]) -> tuple[float, ...]:
    """Distance in miles from the first point to every point of a polyline.

    Repeated consecutive points add zero distance.
    """
    if len(coordinates) < 2:
        raise DomainError("a route polyline needs at least 2 points")
    total = 0.0
    distances = [0.0]
    for start, end in pairwise(coordinates):
        total += haversine_miles(start, end)
        distances.append(total)
    return tuple(distances)


def build_route_geometry(
    coordinates: Sequence[LatLon], provider_distance_miles: float
) -> RouteGeometry:
    """Measure a route polyline and scale its distances to the provider's total.

    IMPLEMENTATION DECISION: the provider's reported distance is the authority for
    the route's length (it follows the real road, our polyline is a simplification
    of it). Every cumulative distance is scaled by the same factor, so positions keep
    their proportions along the road and the last vertex sits exactly at the
    provider's distance.
    """
    if not (math.isfinite(provider_distance_miles) and provider_distance_miles > 0.0):
        raise DomainError(
            f"provider route distance must be positive and finite, got {provider_distance_miles}"
        )
    measured = cumulative_distances(coordinates)
    measured_total = measured[-1]
    if measured_total <= 0.0:
        raise DomainError("route polyline has zero length (all points are identical)")

    scale = provider_distance_miles / measured_total
    # min() guards against a rounding overshoot when the last points repeat.
    scaled = [min(d * scale, provider_distance_miles) for d in measured[:-1]]
    scaled.append(provider_distance_miles)
    return RouteGeometry(coordinates=tuple(coordinates), cumulative_miles=tuple(scaled))


def point_at_distance(geometry: RouteGeometry, distance_miles: float) -> LatLon:
    """Position on the road shape ``distance_miles`` from the start.

    Finds the segment that contains the distance and interpolates along it, so points
    are spaced by distance travelled on the road, not by vertex count (spec v1.0 §5).
    Distances beyond the route's end clamp to the destination.
    """
    if not (math.isfinite(distance_miles) and distance_miles >= 0.0):
        raise DomainError(f"distance along the route must be >= 0, got {distance_miles}")

    points = geometry.coordinates
    cumulative = geometry.cumulative_miles
    if distance_miles == 0.0:
        return points[0]
    if distance_miles >= geometry.total_miles:
        return points[-1]

    # cumulative[i - 1] <= distance < cumulative[i]; that segment has positive length,
    # so zero-length segments (repeated points) are never divided by.
    i = bisect_right(cumulative, distance_miles)
    segment_start = cumulative[i - 1]
    fraction = (distance_miles - segment_start) / (cumulative[i] - segment_start)
    return _interpolate(points[i - 1], points[i], fraction)


def bearing(a: LatLon, b: LatLon) -> float:
    """Initial great-circle bearing from ``a`` to ``b`` in degrees [0, 360), 0 = north.

    Identical points have no direction; the result is then 0.
    """
    phi1, phi2 = math.radians(a.lat), math.radians(b.lat)
    delta_lambda = math.radians(b.lon - a.lon)
    y = math.sin(delta_lambda) * math.cos(phi2)
    x = math.cos(phi1) * math.sin(phi2) - math.sin(phi1) * math.cos(phi2) * math.cos(delta_lambda)
    degrees = math.degrees(math.atan2(y, x)) % 360.0
    # A tiny negative angle modulo 360 rounds to exactly 360.0; keep the range [0, 360).
    return 0.0 if degrees == 360.0 else degrees


def offset_point(point: LatLon, bearing_deg: float, distance_km: float, side: Side) -> LatLon:
    """Point ``distance_km`` away at a right angle to a direction of travel.

    ``side`` is relative to travelling along ``bearing_deg``. Used for the weather
    corridor and for via-points that force alternative routes.
    """
    if not math.isfinite(bearing_deg):
        raise DomainError(f"bearing must be finite, got {bearing_deg}")
    if not (math.isfinite(distance_km) and distance_km >= 0.0):
        raise DomainError(f"offset distance must be >= 0, got {distance_km}")
    turn = -90.0 if side is Side.LEFT else 90.0
    return destination_point(point, bearing_deg + turn, distance_km)


def destination_point(origin: LatLon, bearing_deg: float, distance_km: float) -> LatLon:
    """Point reached by travelling ``distance_km`` from ``origin`` along a great circle."""
    angular = distance_km / EARTH_MEAN_RADIUS_KM
    theta = math.radians(bearing_deg)
    phi1, lambda1 = math.radians(origin.lat), math.radians(origin.lon)

    sin_phi2 = math.sin(phi1) * math.cos(angular) + math.cos(phi1) * math.sin(angular) * math.cos(
        theta
    )
    phi2 = math.asin(max(-1.0, min(1.0, sin_phi2)))
    lambda2 = lambda1 + math.atan2(
        math.sin(theta) * math.sin(angular) * math.cos(phi1),
        math.cos(angular) - math.sin(phi1) * sin_phi2,
    )
    lon = (math.degrees(lambda2) + 540.0) % 360.0 - 180.0
    return LatLon(lat=math.degrees(phi2), lon=lon)


def _central_angle(a: LatLon, b: LatLon) -> float:
    """Angle between two points seen from the Earth's centre, in radians (haversine)."""
    phi1, phi2 = math.radians(a.lat), math.radians(b.lat)
    half_d_phi = (phi2 - phi1) / 2.0
    half_d_lambda = math.radians(b.lon - a.lon) / 2.0
    h = math.sin(half_d_phi) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(half_d_lambda) ** 2
    return 2.0 * math.asin(math.sqrt(min(1.0, h)))


def _interpolate(a: LatLon, b: LatLon, fraction: float) -> LatLon:
    """Point ``fraction`` of the way from ``a`` to ``b`` along the great circle.

    Interpolating on the great circle (not linearly in lat/lon) keeps the result
    consistent with ``haversine_miles``: the point at half a segment is exactly
    half of its haversine length from each end.
    """
    if fraction <= 0.0:
        return a
    if fraction >= 1.0:
        return b
    delta = _central_angle(a, b)
    if delta == 0.0:
        return a

    phi1, lambda1 = math.radians(a.lat), math.radians(a.lon)
    phi2, lambda2 = math.radians(b.lat), math.radians(b.lon)
    weight_a = math.sin((1.0 - fraction) * delta) / math.sin(delta)
    weight_b = math.sin(fraction * delta) / math.sin(delta)
    x = weight_a * math.cos(phi1) * math.cos(lambda1) + weight_b * math.cos(phi2) * math.cos(
        lambda2
    )
    y = weight_a * math.cos(phi1) * math.sin(lambda1) + weight_b * math.cos(phi2) * math.sin(
        lambda2
    )
    z = weight_a * math.sin(phi1) + weight_b * math.sin(phi2)
    return LatLon(
        lat=math.degrees(math.atan2(z, math.hypot(x, y))), lon=math.degrees(math.atan2(y, x))
    )
