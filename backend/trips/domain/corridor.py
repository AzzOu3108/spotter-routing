"""Weather corridor around the routes: which locations to fetch and the heatmap.

ASSESSMENT REQUIREMENT: a weather heatmap along the trip corridor with a 0-48 hour
forecast slider.

IMPLEMENTATION DECISION (spec v1.1 §B, adapted): the corridor is a band around every
route, sampled along the road and at fixed distances to each side, snapped to a
lat/lon grid so the three routes share cells. The weather provider is called once per
cell, and checkpoints and corridor share one location budget (``WEATHER_LOCATION_BUDGET``),
because each location counts as a provider call (measured 2026-12-07). When points do
not fit, the grid is coarsened; points are never dropped at random.
"""

import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from trips.domain.errors import DomainError
from trips.domain.forecast_hour import hour_for_hourly_total, sample_forecast
from trips.domain.geo import KM_PER_MILE, Side, bearing, offset_point, point_at_distance
from trips.domain.models import HourlyForecast, LatLon, Route
from trips.domain.risk import assess_weather

CORRIDOR_SAMPLE_SPACING_KM = 16.0
CORRIDOR_OFFSETS_KM = (20.0, 40.0)
# Grid cell sizes tried from finest to coarsest (v1.1 §B starts at 0.1°, ~11 km).
GRID_CELL_SIZES_DEG = (0.1, 0.15, 0.2, 0.3, 0.5, 0.75, 1.0, 1.5, 2.0)
HEATMAP_HOURS = 48
_KM_PER_DEGREE = 111.0  # of latitude; only used to describe cell sizes to users


@dataclass(frozen=True, slots=True)
class WeatherGridPlan:
    """The unique weather locations to fetch and which one each point uses.

    ``cells`` lists checkpoint cells first, then corridor cells, in a deterministic
    order. ``checkpoint_cells[r][i]`` is the cell of checkpoint ``i`` on route ``r``;
    ``corridor_cells`` are the (unique) cells drawn as heatmap points.
    """

    cells: tuple[LatLon, ...]
    checkpoint_cells: tuple[tuple[int, ...], ...]
    corridor_cells: tuple[int, ...]
    checkpoint_cell_deg: float
    corridor_cell_deg: float | None
    raw_corridor_point_count: int
    warnings: tuple[str, ...]

    @property
    def corridor_points(self) -> tuple[LatLon, ...]:
        return tuple(self.cells[i] for i in self.corridor_cells)


@dataclass(frozen=True, slots=True)
class CorridorHeatmap:
    """Risk score (0-4, ``None`` = no data) per corridor point per hour after departure."""

    hours_utc: tuple[datetime, ...]
    points: tuple[LatLon, ...]
    risk_scores: tuple[tuple[int | None, ...], ...]
    cell_size_deg: float | None
    legend: str


def plan_weather_grid(
    routes: Sequence[Route],
    checkpoint_positions: Sequence[Sequence[LatLon]],
    budget: int,
) -> WeatherGridPlan:
    """Choose the weather locations for all checkpoints and the corridor.

    IMPLEMENTATION DECISION: checkpoint cells come first and are never dropped; they
    use the finest grid that fits the budget (a warning is added if that is coarser
    than 0.1°). The corridor then uses the finest grid, no finer than the
    checkpoints', whose new cells fit in what is left; if none fits, the corridor is
    left out with a warning.
    """
    if budget < 1:
        raise DomainError(f"weather location budget must be at least 1, got {budget}")
    if not routes or len(routes) != len(checkpoint_positions):
        raise DomainError("need at least one route and one checkpoint list per route")

    warnings: list[str] = []
    all_checkpoints = [p for positions in checkpoint_positions for p in positions]
    checkpoint_size = next(
        (s for s in GRID_CELL_SIZES_DEG if len({_snap(p, s) for p in all_checkpoints}) <= budget),
        None,
    )
    if checkpoint_size is None:
        raise DomainError(
            f"{len(all_checkpoints)} checkpoints cannot fit a weather budget of {budget} locations"
        )
    if checkpoint_size != GRID_CELL_SIZES_DEG[0]:
        warnings.append(
            f"Checkpoint weather was looked up on a {_describe(checkpoint_size)} grid to stay "
            "within the weather request limit"
        )

    cells: dict[LatLon, int] = {}

    def cell_index(point: LatLon, size: float) -> int:
        return cells.setdefault(_snap(point, size), len(cells))

    checkpoint_cells = tuple(
        tuple(cell_index(p, checkpoint_size) for p in positions)
        for positions in checkpoint_positions
    )

    corridor_points = [p for route in routes for p in _corridor_samples(route)]
    remaining = budget - len(cells)
    corridor_size = None
    for size in GRID_CELL_SIZES_DEG[GRID_CELL_SIZES_DEG.index(checkpoint_size) :]:
        new_cells = {cell for p in corridor_points if (cell := _snap(p, size)) not in cells}
        if len(new_cells) <= remaining:
            corridor_size = size
            break

    if corridor_size is None:
        corridor_cells: tuple[int, ...] = ()
        warnings.append(
            "The weather corridor was left out to stay within the weather request limit"
        )
    else:
        corridor_cells = tuple(dict.fromkeys(cell_index(p, corridor_size) for p in corridor_points))

    return WeatherGridPlan(
        cells=tuple(cells),
        checkpoint_cells=checkpoint_cells,
        corridor_cells=corridor_cells,
        checkpoint_cell_deg=checkpoint_size,
        corridor_cell_deg=corridor_size,
        raw_corridor_point_count=len(corridor_points),
        warnings=tuple(warnings),
    )


def forecast_window(
    departure: datetime, longest_duration_seconds: float
) -> tuple[datetime, datetime]:
    """First and last forecast hour (UTC, inclusive) one analysis needs.

    IMPLEMENTATION DECISION (spec v1.1 §B): one window covers both the heatmap
    (departure hour to +48 h) and every checkpoint ETA, so all weather is fetched in
    one go. The last hour is the later of departure hour + 48 h and the forecast hour
    that closes the latest arrival (rain totals stamped T cover the hour before T).
    """
    if departure.tzinfo is None or departure.utcoffset() is None:
        raise DomainError("departure time must be timezone-aware, got a naive datetime")
    if not (math.isfinite(longest_duration_seconds) and longest_duration_seconds >= 0):
        raise DomainError(f"trip duration must be >= 0, got {longest_duration_seconds}")
    first = departure.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    arrival = departure + timedelta(seconds=longest_duration_seconds)
    return first, max(first + timedelta(hours=HEATMAP_HOURS), hour_for_hourly_total(arrival))


def build_corridor_heatmap(
    plan: WeatherGridPlan,
    forecasts: Sequence[HourlyForecast | None],
    departure: datetime,
    load_weight_lb: float,
) -> CorridorHeatmap:
    """Risk at every corridor point for each hour from departure to departure + 48 h.

    ``forecasts`` is aligned with ``plan.cells`` (``None`` = the fetch failed).
    Hour 0 is the departure hour rounded down (UTC). There are always 49 hours; hours
    or points without data are ``None``, never shortened arrays (spec v1.1 §B).

    IMPLEMENTATION DECISION (spec v1.1 §B): each value is classified with the same
    function as the checkpoints (``assess_weather``: worst of wind, rain and snow,
    load rules applied), using the forecast stamped at that hour.
    """
    if len(forecasts) != len(plan.cells):
        raise DomainError("need exactly one forecast (or None) per planned weather cell")
    if departure.tzinfo is None or departure.utcoffset() is None:
        raise DomainError("departure time must be timezone-aware, got a naive datetime")

    first_hour = departure.astimezone(UTC).replace(minute=0, second=0, microsecond=0)
    hours = tuple(first_hour + timedelta(hours=h) for h in range(HEATMAP_HOURS + 1))
    no_data: tuple[int | None, ...] = (None,) * len(hours)

    risk_scores = []
    for index in plan.corridor_cells:
        forecast = forecasts[index]
        if forecast is None:
            risk_scores.append(no_data)
        else:
            risk_scores.append(tuple(_risk_score(forecast, h, load_weight_lb) for h in hours))

    size = plan.corridor_cell_deg
    legend = "Forecast risk at departure + N h"
    if size is not None:
        # The frontend adds that band edges are smoothed for display (ForecastPanel.tsx).
        legend += f"; sampled on a {_describe(size)} grid"
    return CorridorHeatmap(
        hours_utc=hours,
        points=plan.corridor_points,
        risk_scores=tuple(risk_scores),
        cell_size_deg=size,
        legend=legend,
    )


def _corridor_samples(route: Route) -> Iterator[LatLon]:
    """Points along the route (start and end included) and beside it on both sides."""
    geometry = route.geometry
    total = route.distance_miles
    count = max(1, math.ceil(total * KM_PER_MILE / CORRIDOR_SAMPLE_SPACING_KM))
    step = total / count  # at most the sample spacing, ends exactly at the destination
    for k in range(count + 1):
        distance = min(k * step, total)
        centre = point_at_distance(geometry, distance)
        heading = bearing(
            point_at_distance(geometry, max(0.0, distance - step / 2)),
            point_at_distance(geometry, min(total, distance + step / 2)),
        )
        yield centre
        for offset_km in CORRIDOR_OFFSETS_KM:
            for side in Side:
                yield offset_point(centre, heading, offset_km, side)


def _snap(point: LatLon, size: float) -> LatLon:
    """Centre of the grid cell containing ``point`` (half-up, so it is deterministic)."""
    return LatLon(
        lat=round(math.floor(point.lat / size + 0.5) * size, 6),
        lon=round(math.floor(point.lon / size + 0.5) * size, 6),
    )


def _risk_score(forecast: HourlyForecast, hour: datetime, load_weight_lb: float) -> int | None:
    level = assess_weather(sample_forecast(forecast, hour), load_weight_lb).overall
    return None if level is None else level.score


def _describe(size_deg: float) -> str:
    return f"{size_deg}° (~{round(size_deg * _KM_PER_DEGREE)} km)"
