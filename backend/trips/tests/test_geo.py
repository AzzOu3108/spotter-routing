"""Tests for trips.domain.geo (DEV-8)."""

import math

import pytest

from trips.domain.errors import DomainError
from trips.domain.geo import (
    EARTH_MEAN_RADIUS_MILES,
    Side,
    bearing,
    build_route_geometry,
    cumulative_distances,
    destination_point,
    haversine_miles,
    offset_point,
    point_at_distance,
)
from trips.domain.models import LatLon

CHICAGO = LatLon(41.8781, -87.6298)
DENVER = LatLon(39.7392, -104.9903)
NEW_YORK = LatLon(40.7128, -74.0060)
LOS_ANGELES = LatLon(34.0522, -118.2437)
DALLAS = LatLon(32.7767, -96.7970)
HOUSTON = LatLon(29.7604, -95.3698)
SEATTLE = LatLon(47.6062, -122.3321)
MIAMI = LatLon(25.7617, -80.1918)
MINNEAPOLIS = LatLon(44.9778, -93.2650)
NEW_ORLEANS = LatLon(29.9511, -90.0715)

# Length of one degree of arc on the model sphere.
MILES_PER_DEGREE = math.radians(1.0) * EARTH_MEAN_RADIUS_MILES


# --- haversine_miles ------------------------------------------------------------------


# Reference: WGS84 ellipsoid geodesic distances computed with GeographicLib 2.1
# (Geodesic.WGS84.Inverse) for these exact coordinates, 2026-12-07.
@pytest.mark.parametrize(
    ("a", "b", "reference_miles"),
    [
        (CHICAGO, DENVER, 920.46),
        (NEW_YORK, LOS_ANGELES, 2450.95),
        (DALLAS, HOUSTON, 224.30),
        (SEATTLE, MIAMI, 2734.33),
        (MINNEAPOLIS, NEW_ORLEANS, 1050.84),
    ],
)
def test_city_pair_distances_within_half_a_percent(
    a: LatLon, b: LatLon, reference_miles: float
) -> None:
    assert haversine_miles(a, b) == pytest.approx(reference_miles, rel=0.005)


def test_haversine_is_symmetric_and_zero_for_same_point() -> None:
    assert haversine_miles(CHICAGO, DENVER) == pytest.approx(haversine_miles(DENVER, CHICAGO))
    assert haversine_miles(CHICAGO, CHICAGO) == 0.0


# --- cumulative_distances ------------------------------------------------------------------


def test_cumulative_distances_start_at_zero_and_add_segments() -> None:
    distances = cumulative_distances([CHICAGO, DENVER, LOS_ANGELES])
    assert distances[0] == 0.0
    assert distances[1] == pytest.approx(haversine_miles(CHICAGO, DENVER))
    assert distances[2] == pytest.approx(
        haversine_miles(CHICAGO, DENVER) + haversine_miles(DENVER, LOS_ANGELES)
    )


def test_cumulative_distances_repeated_points_add_nothing() -> None:
    assert cumulative_distances([CHICAGO, CHICAGO, DENVER, DENVER])[:2] == (0.0, 0.0)


@pytest.mark.parametrize("coordinates", [[], [CHICAGO]])
def test_cumulative_distances_need_two_points(coordinates: list[LatLon]) -> None:
    with pytest.raises(DomainError, match="at least 2 points"):
        cumulative_distances(coordinates)


# --- build_route_geometry --------------------------------------------------------------


def test_geometry_is_scaled_to_the_provider_distance() -> None:
    coordinates = [CHICAGO, DENVER, LOS_ANGELES]
    measured = cumulative_distances(coordinates)
    geometry = build_route_geometry(coordinates, provider_distance_miles=2100.0)

    assert geometry.total_miles == 2100.0  # exact, not approximate
    # Proportions along the road are kept.
    assert geometry.cumulative_miles[1] / 2100.0 == pytest.approx(measured[1] / measured[2])


def test_geometry_with_trailing_repeated_points_stays_monotonic() -> None:
    geometry = build_route_geometry([CHICAGO, DENVER, DENVER, DENVER], 1000.3)
    assert geometry.cumulative_miles[-3:] == (1000.3, 1000.3, 1000.3)


def test_single_point_geometry_is_rejected() -> None:
    with pytest.raises(DomainError, match="at least 2 points"):
        build_route_geometry([CHICAGO], 10.0)


def test_zero_length_geometry_is_rejected() -> None:
    with pytest.raises(DomainError, match="zero length"):
        build_route_geometry([CHICAGO, CHICAGO], 10.0)


@pytest.mark.parametrize("distance", [0.0, -5.0, math.nan, math.inf])
def test_invalid_provider_distance_is_rejected(distance: float) -> None:
    with pytest.raises(DomainError, match="provider route distance"):
        build_route_geometry([CHICAGO, DENVER], distance)


# --- point_at_distance --------------------------------------------------------------------


def _l_shaped_route() -> list[LatLon]:
    """East one degree along the equator, then north one degree: two equal legs."""
    return [LatLon(0.0, 0.0), LatLon(0.0, 1.0), LatLon(1.0, 1.0)]


def test_point_at_vertex_distance_is_exactly_that_vertex() -> None:
    coordinates = [CHICAGO, DENVER, LOS_ANGELES]
    geometry = build_route_geometry(coordinates, 2100.0)
    assert point_at_distance(geometry, geometry.cumulative_miles[1]) == DENVER


def test_point_at_half_a_segment_is_its_midpoint() -> None:
    geometry = build_route_geometry([CHICAGO, DENVER], haversine_miles(CHICAGO, DENVER))
    half = geometry.total_miles / 2
    middle = point_at_distance(geometry, half)
    assert haversine_miles(CHICAGO, middle) == pytest.approx(half, rel=1e-9)
    assert haversine_miles(middle, DENVER) == pytest.approx(half, rel=1e-9)


def test_point_at_ends_and_beyond_clamps() -> None:
    geometry = build_route_geometry([CHICAGO, DENVER], 1000.0)
    assert point_at_distance(geometry, 0.0) == CHICAGO
    assert point_at_distance(geometry, 1000.0) == DENVER
    assert point_at_distance(geometry, 5000.0) == DENVER


@pytest.mark.parametrize("distance", [-0.001, math.nan])
def test_point_at_invalid_distance_is_rejected(distance: float) -> None:
    geometry = build_route_geometry([CHICAGO, DENVER], 1000.0)
    with pytest.raises(DomainError, match=">= 0"):
        point_at_distance(geometry, distance)


def test_points_follow_the_road_not_the_straight_chord() -> None:
    geometry = build_route_geometry(_l_shaped_route(), 2 * MILES_PER_DEGREE)
    leg = MILES_PER_DEGREE

    # Halfway along the road is the corner, not the midpoint of the diagonal.
    corner = point_at_distance(geometry, leg)
    assert (corner.lat, corner.lon) == pytest.approx((0.0, 1.0), abs=1e-9)

    first_leg_middle = point_at_distance(geometry, leg / 2)
    assert (first_leg_middle.lat, first_leg_middle.lon) == pytest.approx((0.0, 0.5), abs=1e-9)

    second_leg_middle = point_at_distance(geometry, 1.5 * leg)
    assert (second_leg_middle.lat, second_leg_middle.lon) == pytest.approx((0.5, 1.0), abs=1e-9)


def test_points_are_evenly_spaced_along_a_curved_route() -> None:
    # A quarter circle of radius 1 degree around (40, -100), drawn as 30 equal segments
    # (equal by symmetry: every vertex is the same distance from the centre).
    centre = LatLon(40.0, -100.0)
    radius_km = MILES_PER_DEGREE * 1.609344
    coordinates = [destination_point(centre, step * 3.0, radius_km) for step in range(31)]
    geometry = build_route_geometry(coordinates, 250.0)

    # Every tenth of the road distance is exactly three segments further along.
    for k in range(11):
        sample = point_at_distance(geometry, geometry.total_miles * k / 10)
        vertex = coordinates[3 * k]
        assert (sample.lat, sample.lon) == pytest.approx((vertex.lat, vertex.lon), abs=1e-6)

    # Spacing by the straight chord would put the halfway point somewhere else entirely.
    halfway = point_at_distance(geometry, geometry.total_miles / 2)
    chord_middle = LatLon(
        (coordinates[0].lat + coordinates[-1].lat) / 2,
        (coordinates[0].lon + coordinates[-1].lon) / 2,
    )
    assert haversine_miles(halfway, chord_middle) > 15.0


def test_zero_length_segments_do_not_break_interpolation() -> None:
    coordinates = [CHICAGO, CHICAGO, DENVER, DENVER, LOS_ANGELES]
    geometry = build_route_geometry(coordinates, 2100.0)
    corner = geometry.cumulative_miles[2]

    assert point_at_distance(geometry, corner) == DENVER
    assert point_at_distance(geometry, 0.0) == CHICAGO
    beyond = point_at_distance(geometry, corner + 1.0)
    assert haversine_miles(DENVER, beyond) == pytest.approx(
        1.0 * cumulative_distances(coordinates)[-1] / 2100.0, rel=1e-6
    )


# --- bearing ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("destination", "expected"),
    [
        (LatLon(1.0, 0.0), 0.0),
        (LatLon(0.0, 1.0), 90.0),
        (LatLon(-1.0, 0.0), 180.0),
        (LatLon(0.0, -1.0), 270.0),
    ],
)
def test_bearing_cardinal_directions(destination: LatLon, expected: float) -> None:
    assert bearing(LatLon(0.0, 0.0), destination) == pytest.approx(expected)


def test_bearing_is_in_range_for_real_routes() -> None:
    for a, b in [(CHICAGO, DENVER), (DENVER, CHICAGO), (SEATTLE, MIAMI), (CHICAGO, CHICAGO)]:
        assert 0.0 <= bearing(a, b) < 360.0


# --- offset_point ---------------------------------------------------------------------


@pytest.mark.parametrize("latitude", [25.0, 37.0, 49.0])
@pytest.mark.parametrize("travel_bearing", [0.0, 45.0, 90.0, 200.0, 315.0])
@pytest.mark.parametrize("distance_km", [1.0, 20.0, 80.0])
@pytest.mark.parametrize("side", [Side.LEFT, Side.RIGHT])
def test_offset_moves_the_distance_at_right_angles(
    latitude: float, travel_bearing: float, distance_km: float, side: Side
) -> None:
    origin = LatLon(latitude, -95.0)
    moved = offset_point(origin, travel_bearing, distance_km, side)

    assert haversine_miles(origin, moved) * 1.609344 == pytest.approx(distance_km, rel=0.01)
    expected = (travel_bearing + (-90.0 if side is Side.LEFT else 90.0)) % 360.0
    angle_error = (bearing(origin, moved) - expected + 180.0) % 360.0 - 180.0
    assert abs(angle_error) < 0.5


def test_left_and_right_offsets_are_on_opposite_sides() -> None:
    origin = LatLon(40.0, -100.0)
    left = offset_point(origin, 0.0, 10.0, Side.LEFT)  # travelling north
    right = offset_point(origin, 0.0, 10.0, Side.RIGHT)
    assert left.lon < origin.lon < right.lon


def test_zero_offset_returns_the_same_place() -> None:
    moved = offset_point(CHICAGO, 30.0, 0.0, Side.LEFT)
    assert (moved.lat, moved.lon) == pytest.approx((CHICAGO.lat, CHICAGO.lon), abs=1e-12)


@pytest.mark.parametrize(
    ("bearing_deg", "distance_km", "message"),
    [
        (0.0, -1.0, "offset distance"),
        (0.0, math.nan, "offset distance"),
        (math.inf, 1.0, "bearing"),
    ],
)
def test_offset_rejects_invalid_input(bearing_deg: float, distance_km: float, message: str) -> None:
    with pytest.raises(DomainError, match=message):
        offset_point(CHICAGO, bearing_deg, distance_km, Side.RIGHT)
