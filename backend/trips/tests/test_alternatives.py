"""Tests for via-point alternatives: the domain rules and the service (DEV-18).

The real cases use TomTom responses recorded on 2026-12-07 for Chicago -> Denver
(``fixtures/providers/tomtom/tomtom_chi_den_via_*``): a via-point 15% of the
route length to the left (south) and right (north) of the fastest route's
midpoint, and one 10% to the right, which comes back as an 82% duplicate.
"""

import gzip
import json
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from functools import cache

import pytest

from trips.domain.alternatives import (
    MAX_LENGTH_RATIO,
    VIA_OFFSET_SHARE,
    Rejection,
    judge_alternative,
    overlap_share,
    stays_in_us,
    too_short_for_alternatives,
    via_points,
)
from trips.domain.errors import DomainError
from trips.domain.geo import (
    KM_PER_MILE,
    Side,
    build_route_geometry,
    cumulative_distances,
    destination_point,
    haversine_miles,
    point_at_distance,
)
from trips.domain.models import LatLon, Route, RouteSource
from trips.providers.errors import NoRouteError, ProviderError, ProviderTimeoutError
from trips.providers.routing.fixture import FIXTURE_DIR, FixtureRoutingProvider
from trips.providers.routing.tomtom_parser import parse_routes
from trips.services.route_alternatives import TripLeg, add_via_point_alternatives

CHICAGO = LatLon(41.8781, -87.6298)
DENVER = LatLon(39.7392, -104.9903)
DEPARTURE = datetime(2026, 12, 8, 15, tzinfo=UTC)
LEG = TripLeg(CHICAGO, DENVER, DEPARTURE, 35000)


@cache
def _provider_routes() -> tuple[Route, ...]:
    return tuple(FixtureRoutingProvider().get_routes(CHICAGO, DENVER, DEPARTURE, 35000))


def _fastest() -> Route:
    return _provider_routes()[0]


@cache
def _recorded(name: str) -> Route:
    with gzip.open(FIXTURE_DIR / f"tomtom_chi_den_via_{name}.json.gz", "rt", encoding="utf-8") as f:
        (route,) = parse_routes(json.load(f), RouteSource.VIA_POINT_ALTERNATIVE)
    return route


def _line(*points: LatLon, route_id: str = "route_1", hours: float = 1.0) -> Route:
    """A route along straight segments, with the polyline's own length."""
    dense = [
        point_at_distance(build_route_geometry(points, cumulative_distances(points)[-1]), d)
        for d in _steps(cumulative_distances(points)[-1], 0.1)
    ]
    distance = cumulative_distances(dense)[-1]
    return Route(
        route_id=route_id,
        geometry=build_route_geometry(dense, distance),
        distance_miles=distance,
        duration_seconds=hours * 3600,
        source=RouteSource.PROVIDER,
    )


def _steps(total: float, spacing: float) -> list[float]:
    count = max(1, int(total / spacing))
    return [total * k / count for k in range(count + 1)]


def _shifted(route: Route, km: float, bearing_deg: float = 0.0) -> Route:
    """The same route moved ``km`` towards ``bearing_deg`` (0 = north)."""
    points = [destination_point(p, bearing_deg, km) for p in route.geometry.coordinates]
    return replace(_line(*points), route_id=route.route_id)


# --- Via-points ---------------------------------------------------------------------------------


def test_via_points_are_beside_the_midpoint_on_both_sides_left_first() -> None:
    fastest = _fastest()
    middle = point_at_distance(fastest.geometry, fastest.distance_miles / 2)

    left, right = via_points(fastest, CHICAGO, DENVER)

    assert (left.side, right.side) == (Side.LEFT, Side.RIGHT)
    # Driving west, left is south and right is north.
    assert left.position.lat < middle.lat < right.position.lat
    expected_km = fastest.distance_miles * KM_PER_MILE * VIA_OFFSET_SHARE
    for via in (left, right):
        assert haversine_miles(middle, via.position) * KM_PER_MILE == pytest.approx(expected_km)


# 10% of the trip is 2 km at 20 km = 12.4274 miles.
@pytest.mark.parametrize(("miles", "too_short"), [(12.427, True), (12.428, False), (1000.0, False)])
def test_trips_whose_ten_percent_is_under_2_km_are_too_short(miles: float, too_short: bool) -> None:
    start = LatLon(40.0, -100.0)
    route = _with_length(_line(start, destination_point(start, 90.0, 20.0)), miles)
    assert too_short_for_alternatives(route) is too_short


def test_via_points_match_the_requests_recorded_in_the_spike() -> None:
    # The live TomTom requests of 2026-12-07 used these via-points (15% offset).
    left, right = via_points(_fastest(), CHICAGO, DENVER)
    assert (left.position.lat, left.position.lon) == pytest.approx((38.751, -96.274), abs=1e-3)
    assert (right.position.lat, right.position.lon) == pytest.approx((43.110, -96.625), abs=1e-3)


def test_no_via_points_for_a_short_trip() -> None:
    start = LatLon(40.0, -100.0)
    with pytest.raises(DomainError, match="too short"):
        via_points(_line(start, destination_point(start, 90.0, 10.0)), start, start)


# --- Overlap ------------------------------------------------------------------------------------


def test_a_route_overlaps_itself_completely() -> None:
    assert overlap_share(_fastest(), _fastest()) == 1.0


@pytest.mark.parametrize(("km", "expected"), [(0.8, 1.0), (1.3, 0.0), (5.0, 0.0)])
def test_overlap_counts_points_within_one_kilometre(km: float, expected: float) -> None:
    road = _line(LatLon(40.0, -100.0), LatLon(40.0, -99.0))
    assert overlap_share(_shifted(road, km), road) == expected


@pytest.mark.parametrize("bearing_deg", [90.0, 270.0])
def test_overlap_uses_ground_distance_far_north(bearing_deg: float) -> None:
    # At 64°N a degree of longitude is only ~49 km; 0.8 km east or west must overlap.
    road = _line(LatLon(64.0, -150.0), LatLon(65.0, -150.0))
    assert overlap_share(_shifted(road, 0.8, bearing_deg), road) == 1.0
    assert overlap_share(_shifted(road, 1.3, bearing_deg), road) == 0.0


@pytest.mark.parametrize("latitude", [40.0, 64.0])
@pytest.mark.parametrize("bearing_deg", [0.0, 90.0, 180.0, 270.0])
def test_overlap_finds_the_other_route_in_every_direction(
    bearing_deg: float, latitude: float
) -> None:
    # A diagonal road: its samples cross grid-cell borders all along, so a shifted copy
    # often has its nearest points in a neighbouring cell on the shifted side.
    road = _line(LatLon(latitude, -100.0), LatLon(latitude + 0.5, -99.0))
    assert overlap_share(_shifted(road, 0.9, bearing_deg), road) == 1.0


def test_overlap_is_the_shared_share_of_the_candidate() -> None:
    shared = _line(LatLon(40.0, -100.0), LatLon(40.0, -99.0))
    candidate = _line(LatLon(40.0, -100.0), LatLon(40.0, -99.0), LatLon(41.0, -99.0))
    # About half of the candidate runs on the shared road (~85 km of ~196 km).
    assert overlap_share(candidate, shared) == pytest.approx(85.2 / 196.4, abs=0.02)
    assert overlap_share(shared, candidate) == 1.0


def test_recorded_routes_overlap_as_measured_in_the_spike() -> None:
    fastest = _fastest()
    assert overlap_share(_recorded("left_150"), fastest) == pytest.approx(0.295, abs=0.01)
    assert overlap_share(_recorded("right_150"), fastest) == pytest.approx(0.753, abs=0.01)
    assert overlap_share(_recorded("right_100"), fastest) == pytest.approx(0.816, abs=0.01)


# --- Accept or reject ---------------------------------------------------------------------------


def test_a_distinct_recorded_route_is_accepted() -> None:
    assert judge_alternative(_recorded("left_150"), [_fastest()], _fastest()) is None


def test_a_recorded_route_mostly_on_the_same_roads_is_a_duplicate() -> None:
    rejection = judge_alternative(_recorded("right_100"), [_fastest()], _fastest())
    assert rejection is Rejection.DUPLICATE


def test_a_route_duplicating_any_kept_route_is_rejected() -> None:
    kept = [_fastest(), _recorded("left_150")]
    assert judge_alternative(_recorded("left_150"), kept, _fastest()) is Rejection.DUPLICATE


@pytest.mark.parametrize(("ratio", "rejection"), [(1.5, None), (1.51, Rejection.TOO_LONG)])
def test_routes_longer_than_one_and_a_half_times_the_fastest_are_rejected(
    ratio: float, rejection: Rejection | None
) -> None:
    fastest = _line(LatLon(40.0, -100.0), LatLon(40.0, -98.0))
    detour_lat = 40.0 + 0.1
    candidate = _line(LatLon(40.0, -100.0), LatLon(detour_lat, -99.0), LatLon(40.0, -98.0))
    candidate = _with_length(candidate, fastest.distance_miles * ratio)
    assert ratio == MAX_LENGTH_RATIO or rejection is not None
    assert judge_alternative(candidate, [fastest], fastest) is rejection


def _with_length(route: Route, miles: float) -> Route:
    geometry = build_route_geometry(route.geometry.coordinates, miles)
    return replace(route, geometry=geometry, distance_miles=miles)


def test_a_route_through_canada_is_rejected() -> None:
    # Detroit -> Buffalo through Ontario, the shortest road between them.
    detroit, buffalo = LatLon(42.3314, -83.0458), LatLon(42.8864, -78.8784)
    # South of Lake Erie: Dearborn, Toledo, Cleveland, Erie, then up to Buffalo.
    us_route = _line(
        detroit,
        LatLon(42.33, -83.20),
        LatLon(41.6528, -83.5379),
        LatLon(41.40, -81.70),
        LatLon(41.95, -80.40),
        LatLon(42.40, -79.45),
        LatLon(42.75, -78.80),
        buffalo,
    )
    through_ontario = _line(detroit, LatLon(42.6, -81.0), buffalo)

    assert stays_in_us(us_route) is True
    assert stays_in_us(through_ontario) is False
    assert judge_alternative(through_ontario, [], us_route) is Rejection.LEAVES_US


# --- Service ------------------------------------------------------------------------------------


class ReplayRouting:
    """Answers via requests with a recording (or an error) per side; records the calls."""

    def __init__(self, left: str | ProviderError, right: str | ProviderError) -> None:
        self.answers = {Side.LEFT: left, Side.RIGHT: right}
        self.calls: list[LatLon | None] = []
        self._lock = threading.Lock()
        left_via, right_via = via_points(_fastest(), CHICAGO, DENVER)
        self._side = {left_via.position: Side.LEFT, right_via.position: Side.RIGHT}

    def get_routes(
        self,
        origin: LatLon,
        destination: LatLon,
        departure_utc: datetime,
        load_weight_lb: float,
        via: LatLon | None = None,
    ) -> list[Route]:
        with self._lock:
            self.calls.append(via)
        assert via is not None, "only via requests are expected"
        assert (origin, destination, departure_utc, load_weight_lb) == (
            CHICAGO,
            DENVER,
            DEPARTURE,
            35000,
        )
        answer = self.answers[self._side[via]]
        if isinstance(answer, ProviderError):
            raise answer
        return [replace(_recorded(answer), route_id="route_1")]


def _add(routing: object, routes: tuple[Route, ...] | None = None) -> tuple[Route, ...]:
    provider_routes = routes if routes is not None else (_fastest(),)
    options = add_via_point_alternatives(provider_routes, LEG, routing, 3)  # type: ignore[arg-type]
    assert options.too_short is False
    return options.routes


def test_recorded_via_routes_fill_the_trip_to_three_labelled_routes() -> None:
    routing = ReplayRouting("left_150", "right_150")

    routes = _add(routing)

    assert [(r.route_id, r.source) for r in routes] == [
        ("route_1", RouteSource.DEV_FIXTURE),
        ("route_2", RouteSource.VIA_POINT_ALTERNATIVE),
        ("route_3", RouteSource.VIA_POINT_ALTERNATIVE),
    ]
    assert routes[1].distance_miles == _recorded("left_150").distance_miles
    assert routes[2].distance_miles == _recorded("right_150").distance_miles
    assert len(routing.calls) == 2


@pytest.mark.parametrize("failing", [Side.LEFT, Side.RIGHT])
def test_when_one_side_has_no_route_the_other_is_still_used(failing: Side) -> None:
    error = NoRouteError("via-point is in a lake")
    left: str | ProviderError = error if failing is Side.LEFT else "left_150"
    right: str | ProviderError = error if failing is Side.RIGHT else "right_150"

    routes = _add(ReplayRouting(left, right))

    kept = "right_150" if failing is Side.LEFT else "left_150"
    assert len(routes) == 2
    assert routes[1].route_id == "route_2"
    assert routes[1].distance_miles == _recorded(kept).distance_miles


def test_provider_failures_on_both_sides_keep_the_provider_routes() -> None:
    timeout = ProviderTimeoutError("slow")
    assert _add(ReplayRouting(timeout, timeout)) == (_fastest(),)


def test_a_duplicate_side_is_dropped() -> None:
    routes = _add(ReplayRouting("left_150", "right_100"))
    assert [r.route_id for r in routes] == ["route_1", "route_2"]
    assert routes[1].distance_miles == _recorded("left_150").distance_miles


def test_the_second_side_is_checked_against_the_first_accepted_route() -> None:
    routes = _add(ReplayRouting("left_150", "left_150"))
    assert len(routes) == 2


def test_only_the_missing_routes_are_added() -> None:
    routes = _add(ReplayRouting("left_150", "right_150"), _provider_routes()[:2])
    assert [r.route_id for r in routes] == ["route_1", "route_2", "route_3"]
    assert routes[2].source is RouteSource.VIA_POINT_ALTERNATIVE


def test_no_extra_requests_when_the_provider_returned_three_routes() -> None:
    routing = ReplayRouting("left_150", "right_150")
    assert _add(routing, _provider_routes()) == _provider_routes()
    assert routing.calls == []


def test_via_routes_are_labelled_even_if_the_provider_does_not() -> None:
    class Unlabelled(ReplayRouting):
        def get_routes(self, *args: object, **kwargs: object) -> list[Route]:
            routes = super().get_routes(*args, **kwargs)  # type: ignore[arg-type]
            return [replace(r, source=RouteSource.PROVIDER) for r in routes]

    routes = _add(Unlabelled("left_150", "right_150"))
    assert {r.source for r in routes[1:]} == {RouteSource.VIA_POINT_ALTERNATIVE}


def test_both_sides_are_requested_at_the_same_time() -> None:
    barrier = threading.Barrier(2, timeout=5)

    class Concurrent(ReplayRouting):
        def get_routes(self, *args: object, **kwargs: object) -> list[Route]:
            barrier.wait()  # breaks (and fails the test) unless both calls overlap
            return super().get_routes(*args, **kwargs)  # type: ignore[arg-type]

    assert len(_add(Concurrent("left_150", "right_150"))) == 3


def test_a_short_trip_skips_the_search() -> None:
    start = LatLon(41.8781, -87.6298)
    short = _line(start, destination_point(start, 0.0, 15.0))
    routing = ReplayRouting("left_150", "right_150")

    options = add_via_point_alternatives([short], LEG, routing, 3)  # type: ignore[arg-type]

    assert options.routes == (short,)
    assert options.too_short is True
    assert routing.calls == []


def test_a_via_point_outside_the_us_is_not_requested() -> None:
    # Westbound along the Canadian border: the right (north) via-point is in Canada.
    start, end = LatLon(48.6, -100.0), LatLon(48.6, -110.0)
    border_road = _line(start, end, hours=8)
    asked: list[LatLon | None] = []

    def answer(via: LatLon | None) -> list[Route]:
        asked.append(via)
        assert via is not None
        return [_line(start, via, end)]

    options = add_via_point_alternatives(
        [border_road], TripLeg(start, end, DEPARTURE, 35000), _Routing(answer), 3
    )

    (via,) = asked
    assert via.lat < 48.6  # only the southern side
    assert len(options.routes) == 2


class _Routing:
    def __init__(self, answer: Callable[[LatLon | None], list[Route]]) -> None:
        self.answer = answer

    def get_routes(
        self,
        origin: LatLon,
        destination: LatLon,
        departure_utc: datetime,
        load_weight_lb: float,
        via: LatLon | None = None,
    ) -> list[Route]:
        return self.answer(via)
