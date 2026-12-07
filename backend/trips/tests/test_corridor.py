"""Tests for trips.domain.corridor (DEV-13; forecast_window DEV-14)."""

import random
import time
from datetime import UTC, datetime, timedelta, timezone

import pytest

from trips.domain import corridor, risk
from trips.domain.checkpoints import place_checkpoints
from trips.domain.corridor import (
    GRID_CELL_SIZES_DEG,
    HEATMAP_HOURS,
    WeatherGridPlan,
    build_corridor_heatmap,
    forecast_window,
    plan_weather_grid,
)
from trips.domain.errors import DomainError
from trips.domain.geo import (
    build_route_geometry,
    cumulative_distances,
    destination_point,
    haversine_miles,
)
from trips.domain.models import HourlyForecast, LatLon, Route, RouteSource

KANSAS = LatLon(38.5, -100.0)
DEPARTURE = datetime(2026, 12, 7, 13, 20, tzinfo=UTC)


def _route(coordinates: list[LatLon], route_id: str = "route_1") -> Route:
    distance = cumulative_distances(coordinates)[-1]
    return Route(
        route_id=route_id,
        geometry=build_route_geometry(coordinates, distance),
        distance_miles=distance,
        duration_seconds=distance * 60.0,
        source=RouteSource.PROVIDER,
    )


def _straight_route(
    start: LatLon, heading_deg: float, length_miles: float, route_id: str = "route_1"
) -> Route:
    """A gently curving route: 20 vertices, heading drifting by up to 10 degrees."""
    points = [start]
    step_km = length_miles * 1.609344 / 20
    for i in range(20):
        points.append(destination_point(points[-1], heading_deg + (i % 5) * 2.0, step_km))
    return _route(points, route_id)


def _plan(routes: list[Route], interval: int = 25, budget: int = 250) -> WeatherGridPlan:
    positions = [[c.position for c in place_checkpoints(r, interval)] for r in routes]
    return plan_weather_grid(routes, positions, budget)


def _forecast(first_hour: datetime, hours: int, wind_mph: float = 5.0) -> HourlyForecast:
    return HourlyForecast(
        first_hour_utc=first_hour,
        wind_speed_mph=(wind_mph,) * hours,
        rain_in_per_hr=(0.0,) * hours,
        showers_in_per_hr=(0.0,) * hours,
        snowfall_in_per_hr=(0.0,) * hours,
    )


# --- Planning -----------------------------------------------------------------------------


def test_overlapping_routes_share_cells() -> None:
    base = _straight_route(KANSAS, 90.0, 300.0, "route_1")
    # Two more routes along almost the same road (a few hundred metres apart).
    nearby = [
        _route(
            [LatLon(p.lat + 0.003 * n, p.lon) for p in base.geometry.coordinates], f"route_{n + 1}"
        )
        for n in (1, 2)
    ]
    plan = _plan([base, *nearby])

    # Three copies of the same road share almost every cell: at most 40% of the raw points.
    assert len(plan.corridor_cells) <= 0.4 * plan.raw_corridor_point_count
    assert plan.corridor_cell_deg == 0.1
    assert plan.warnings == ()


def test_every_checkpoint_maps_to_a_nearby_cell() -> None:
    routes = [_straight_route(KANSAS, 80.0 + 10 * n, 500.0, f"route_{n}") for n in range(3)]
    positions = [[c.position for c in place_checkpoints(r, 10)] for r in routes]
    plan = plan_weather_grid(routes, positions, 250)

    half_cell = plan.checkpoint_cell_deg / 2 + 1e-9
    for route_positions, route_cells in zip(positions, plan.checkpoint_cells, strict=True):
        assert len(route_cells) == len(route_positions)  # never dropped
        for point, index in zip(route_positions, route_cells, strict=True):
            cell = plan.cells[index]
            assert abs(cell.lat - point.lat) <= half_cell
            assert abs(cell.lon - point.lon) <= half_cell


def test_checkpoint_cells_come_first() -> None:
    plan = _plan([_straight_route(KANSAS, 90.0, 200.0)])
    checkpoint_indexes = {i for cells in plan.checkpoint_cells for i in cells}
    assert checkpoint_indexes == set(range(len(checkpoint_indexes)))


def test_planning_is_deterministic() -> None:
    routes = [_straight_route(KANSAS, 70.0 + 15 * n, 900.0, f"route_{n}") for n in range(3)]
    assert _plan(routes, budget=120) == _plan(routes, budget=120)


def test_corridor_is_coarsened_before_checkpoints() -> None:
    routes = [_straight_route(KANSAS, 70.0 + 15 * n, 900.0, f"route_{n}") for n in range(3)]
    plan = _plan(routes, interval=50, budget=150)

    assert plan.checkpoint_cell_deg == 0.1
    assert plan.corridor_cell_deg is not None and plan.corridor_cell_deg > 0.1
    assert len(plan.cells) <= 150
    assert plan.warnings == ()


def test_checkpoints_over_budget_use_a_coarser_grid_with_a_warning() -> None:
    routes = [_straight_route(KANSAS, 90.0, 1000.0)]
    checkpoint_count = len(place_checkpoints(routes[0], 10))  # about 100
    plan = _plan(routes, interval=10, budget=60)

    assert plan.checkpoint_cell_deg > 0.1
    assert len(plan.checkpoint_cells[0]) == checkpoint_count  # none dropped
    assert len(plan.cells) <= 60
    assert any("Checkpoint weather" in w for w in plan.warnings)


def test_corridor_is_left_out_when_no_budget_remains() -> None:
    route = _straight_route(KANSAS, 90.0, 200.0)
    positions = [[c.position for c in place_checkpoints(route, 25)]]
    checkpoint_cell_count = len(set(plan_weather_grid([route], positions, 250).checkpoint_cells[0]))

    plan = plan_weather_grid([route], positions, checkpoint_cell_count)

    assert plan.corridor_cells == ()
    assert plan.corridor_cell_deg is None
    assert any("corridor was left out" in w for w in plan.warnings)


def test_short_trip_still_gets_a_band() -> None:
    plan = _plan([_straight_route(KANSAS, 90.0, 5.0)])
    lats = [p.lat for p in plan.corridor_points]
    # +-40 km either side of an east-west road is about 0.72 degrees of latitude.
    assert max(lats) - min(lats) >= 0.6
    assert len(plan.corridor_points) >= 5


@pytest.mark.parametrize("budget", [250, 120])
def test_budget_is_never_exceeded_for_trips_up_to_3000_miles(budget: int) -> None:
    """Property test: seeded random 3-route trips across the US, 10 mi checkpoints."""
    rng = random.Random(20261207 + budget)
    for _ in range(12):
        start = LatLon(rng.uniform(30.0, 45.0), rng.uniform(-120.0, -80.0))
        heading = rng.choice([rng.uniform(60, 120), rng.uniform(240, 300)])
        length = rng.uniform(20.0, 3000.0)
        routes = [
            _straight_route(start, heading + spread, length * (1 + spread / 100), f"route_{n}")
            for n, spread in enumerate((0.0, 4.0, -4.0))
        ]
        plan = _plan(routes, interval=10, budget=budget)

        assert len(plan.cells) <= budget, length
        assert len(set(plan.cells)) == len(plan.cells)
        assert all(
            len(c) == len(place_checkpoints(r, 10))
            for c, r in zip(plan.checkpoint_cells, routes, strict=True)
        )


@pytest.mark.parametrize(("budget", "message"), [(0, "at least 1"), (1, "cannot fit")])
def test_impossible_budgets_are_rejected(budget: int, message: str) -> None:
    far_apart = [[KANSAS, LatLon(KANSAS.lat, KANSAS.lon + 10.0)]]
    with pytest.raises(DomainError, match=message):
        plan_weather_grid([_straight_route(KANSAS, 90.0, 100.0)], far_apart, budget)


def test_routes_and_checkpoint_lists_must_match() -> None:
    with pytest.raises(DomainError, match="one checkpoint list per route"):
        plan_weather_grid([_straight_route(KANSAS, 90.0, 100.0)], [], 250)


def test_grid_sizes_are_finest_first() -> None:
    assert list(GRID_CELL_SIZES_DEG) == sorted(GRID_CELL_SIZES_DEG)
    assert GRID_CELL_SIZES_DEG[0] == 0.1


# --- Heatmap ------------------------------------------------------------------------------


def _small_plan() -> WeatherGridPlan:
    return _plan([_straight_route(KANSAS, 90.0, 40.0)])


def test_heatmap_has_49_hours_from_the_departure_hour() -> None:
    plan = _small_plan()
    first = datetime(2026, 12, 7, 13, 0, tzinfo=UTC)
    forecasts = [_forecast(first, 49)] * len(plan.cells)
    heatmap = build_corridor_heatmap(plan, forecasts, DEPARTURE, 30_000)

    assert len(heatmap.hours_utc) == HEATMAP_HOURS + 1 == 49
    assert heatmap.hours_utc[0] == first  # 13:20 rounded down
    assert heatmap.hours_utc[-1] == first + timedelta(hours=48)
    assert len(heatmap.risk_scores) == len(heatmap.points) == len(plan.corridor_cells)
    assert all(row == (0,) * 49 for row in heatmap.risk_scores)  # calm weather is Low


def test_departure_on_the_hour_starts_at_that_hour() -> None:
    departure = datetime(2026, 12, 7, 8, 0, tzinfo=timezone(timedelta(hours=-5)))
    plan = _small_plan()
    heatmap = build_corridor_heatmap(plan, [None] * len(plan.cells), departure, 30_000)
    assert heatmap.hours_utc[0] == datetime(2026, 12, 7, 13, 0, tzinfo=UTC)


def test_missing_forecast_hours_are_null_not_shorter_arrays() -> None:
    plan = _small_plan()
    first = datetime(2026, 12, 7, 13, 0, tzinfo=UTC)
    forecasts: list[HourlyForecast | None] = [_forecast(first, 10)] * len(plan.cells)
    forecasts[plan.corridor_cells[0]] = None  # this cell's fetch failed

    heatmap = build_corridor_heatmap(plan, forecasts, DEPARTURE, 30_000)

    assert all(len(row) == 49 for row in heatmap.risk_scores)
    assert heatmap.risk_scores[0] == (None,) * 49
    covered = heatmap.risk_scores[1]
    assert covered[:10] == (0,) * 10 and covered[10:] == (None,) * 39


def test_heatmap_applies_the_load_rules() -> None:
    plan = _small_plan()
    first = datetime(2026, 12, 7, 13, 0, tzinfo=UTC)
    windy = [_forecast(first, 49, wind_mph=50.0)] * len(plan.cells)

    light = build_corridor_heatmap(plan, windy, DEPARTURE, 30_000)
    heavy = build_corridor_heatmap(plan, windy, DEPARTURE, 30_001)

    assert light.risk_scores[0][0] == 3  # Severe
    assert heavy.risk_scores[0][0] == 4  # No Travel: 45-54 mph and over 30,000 lb


def test_corridor_uses_the_same_classifier_as_checkpoints() -> None:
    assert corridor.assess_weather is risk.assess_weather


def test_heatmap_legend_and_cell_size() -> None:
    plan = _small_plan()
    heatmap = build_corridor_heatmap(plan, [None] * len(plan.cells), DEPARTURE, 30_000)
    assert heatmap.cell_size_deg == 0.1
    assert heatmap.legend.startswith("Forecast risk at departure + N h; sampled on a 0.1° (~11 km)")


def test_heatmap_input_validation() -> None:
    plan = _small_plan()
    with pytest.raises(DomainError, match="one forecast"):
        build_corridor_heatmap(plan, [], DEPARTURE, 30_000)
    with pytest.raises(DomainError, match="timezone-aware"):
        build_corridor_heatmap(plan, [None] * len(plan.cells), datetime(2026, 12, 7, 13, 0), 30_000)


def test_full_budget_heatmap_is_fast() -> None:
    routes = [_straight_route(KANSAS, 70.0 + 15 * n, 900.0, f"route_{n}") for n in range(3)]
    plan = _plan(routes, interval=25, budget=250)
    first = datetime(2026, 12, 7, 13, 0, tzinfo=UTC)
    forecasts = [_forecast(first, 49)] * len(plan.cells)

    started = time.perf_counter()
    build_corridor_heatmap(plan, forecasts, DEPARTURE, 30_000)
    assert time.perf_counter() - started < 2.0


def test_corridor_points_lie_near_the_route() -> None:
    route = _straight_route(KANSAS, 90.0, 300.0)
    plan = _plan([route])
    nearest = [
        min(haversine_miles(p, v) for v in route.geometry.coordinates) for p in plan.corridor_points
    ]
    # Points are at most 40 km (~25 mi) beside the road plus half a grid cell.
    assert max(nearest) < 25 + 8 + 15  # + distance to the nearest road vertex


# --- Forecast window (DEV-14) ----------------------------------------------------------


def test_short_trip_window_covers_the_48_hour_heatmap() -> None:
    departure = datetime(2026, 12, 8, 14, 20, tzinfo=timezone(timedelta(hours=-6)))
    assert forecast_window(departure, 3 * 3600) == (
        datetime(2026, 12, 8, 20, tzinfo=UTC),
        datetime(2026, 12, 10, 20, tzinfo=UTC),
    )


def test_long_trip_window_reaches_the_hour_closing_the_arrival() -> None:
    # 20:20Z + 60 h = 2026-12-11T08:20Z; its rain total is stamped 09:00.
    departure = datetime(2026, 12, 8, 20, 20, tzinfo=UTC)
    assert forecast_window(departure, 60 * 3600)[1] == datetime(2026, 12, 11, 9, tzinfo=UTC)


def test_arrival_exactly_on_the_hour_needs_no_extra_hour() -> None:
    departure = datetime(2026, 12, 8, 14, tzinfo=UTC)
    assert forecast_window(departure, 49 * 3600) == (
        departure,
        datetime(2026, 12, 10, 15, tzinfo=UTC),
    )


@pytest.mark.parametrize(
    ("departure", "duration", "message"),
    [
        (datetime(2026, 12, 8, 14), 3600.0, "timezone-aware"),
        (DEPARTURE, -1.0, "duration"),
        (DEPARTURE, float("nan"), "duration"),
        (DEPARTURE, float("inf"), "duration"),
    ],
)
def test_forecast_window_rejects_invalid_input(
    departure: datetime, duration: float, message: str
) -> None:
    with pytest.raises(DomainError, match=message):
        forecast_window(departure, duration)
