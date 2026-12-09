"""The analyze-trip use case: routes, ETA-aware weather risk, ranking and the corridor.

ASSESSMENT REQUIREMENT: up to three truck routes, weather sampled every 10/25/50
miles at the truck's estimated arrival time, the risk table and load rules, the
route ranking with its reason, and a 0-48 h weather heatmap along the corridor.

Stages follow spec v1.0 §4. Every number comes from a provider or a domain
function; this module only orders the calls, collects warnings and times the
stages. Missing data stays missing: an unknown forecast is reported as Unknown and
never replaced by a guess (spec v1.0 §10).
"""

import logging
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from trips.domain.checkpoints import place_checkpoints
from trips.domain.corridor import (
    HEATMAP_HOURS,
    CorridorHeatmap,
    WeatherGridPlan,
    build_corridor_heatmap,
    forecast_window,
    plan_weather_grid,
)
from trips.domain.eta import (
    EtaMethod,
    RestStop,
    TruckPosition,
    build_timeline,
    estimate_eta,
    exceeds_driving_limit,
    truck_position_at,
    with_rest_stops,
)
from trips.domain.forecast_hour import sample_forecast
from trips.domain.models import (
    Checkpoint,
    HourlyForecast,
    LatLon,
    RiskLevel,
    Route,
    RouteSource,
    WeatherSample,
)
from trips.domain.ranking import (
    RiskSegment,
    RouteCandidate,
    RouteSummary,
    rank_routes,
    summarize_route,
)
from trips.domain.risk import RiskAssessment, assess_weather
from trips.domain.simplify import simplify_line
from trips.providers.errors import (
    NoRouteError,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
)
from trips.providers.routing.base import DEV_FIXTURE_WARNING, RoutingProvider
from trips.providers.weather.base import WeatherProvider
from trips.services.route_alternatives import TripLeg, add_via_point_alternatives

logger = logging.getLogger(__name__)

# ASSESSMENT REQUIREMENT: compare three routes.
MAX_ROUTES = 3

_NO_WEATHER = WeatherSample(
    wind_speed_mph=None, rain_in_per_hr=None, showers_in_per_hr=None, snowfall_in_per_hr=None
)


class Severity(StrEnum):
    """How prominently the UI shows a warning."""

    INFO = "info"
    WARNING = "warning"
    DANGER = "danger"


class WarningCode(StrEnum):
    FEWER_ROUTES = "fewer_routes"
    WEATHER_UNAVAILABLE = "weather_unavailable"
    MISSING_FORECAST = "missing_forecast"
    DRIVING_LIMIT = "driving_limit"
    ALL_ROUTES_NO_TRAVEL = "all_routes_no_travel"
    WEATHER_GRID = "weather_grid"
    DEV_FIXTURE = "dev_fixture"


@dataclass(frozen=True, slots=True)
class TripWarning:
    code: WarningCode
    severity: Severity
    message: str


@dataclass(frozen=True, slots=True)
class TripEndpoint:
    """An origin or destination as the user picked it from the suggestions."""

    label: str
    position: LatLon


@dataclass(frozen=True, slots=True)
class TripRequest:
    """A validated analysis request (the API layer validates; see serializers)."""

    origin: TripEndpoint
    destination: TripEndpoint
    origin_timezone: str
    departure: datetime  # aware, in the origin's UTC offset
    load_weight_lb: float
    checkpoint_interval_miles: int
    # Optional approximate rest breaks in the ETAs (DEV-28); off by default.
    include_rest_breaks: bool = False


@dataclass(frozen=True, slots=True)
class CheckpointResult:
    checkpoint: Checkpoint
    eta: datetime  # in the departure's UTC offset
    weather: WeatherSample  # all None when the cell has no forecast
    risk: RiskAssessment


@dataclass(frozen=True, slots=True)
class RouteResult:
    route: Route
    label: str
    rank: int  # 1 = recommended
    eta_method: EtaMethod
    arrival: datetime
    exceeds_driving_limit: bool
    display_line: tuple[LatLon, ...]  # simplified for the map; calculations use route
    summary: RouteSummary
    checkpoints: tuple[CheckpointResult, ...]
    positions_by_hour: tuple[TruckPosition, ...]  # departure + 0 h ... + 48 h
    rest_stops: tuple[RestStop, ...]  # empty unless the request includes rest breaks

    @property
    def recommended(self) -> bool:
        return self.rank == 1


@dataclass(frozen=True, slots=True)
class Recommendation:
    route_id: str
    label: str
    reason: str


@dataclass(frozen=True, slots=True)
class TripAnalysis:
    request: TripRequest
    routes: tuple[RouteResult, ...]  # in the provider's order
    recommendation: Recommendation
    corridor: CorridorHeatmap
    warnings: tuple[TripWarning, ...]


@dataclass(frozen=True, slots=True)
class _RoutePlan:
    """A route with its checkpoints and arrival times, before weather."""

    route: Route
    label: str
    eta_method: EtaMethod
    checkpoints: tuple[Checkpoint, ...]
    etas: tuple[datetime, ...]
    arrival: datetime
    travel_seconds: float  # departure to arrival, rest stops included
    positions_by_hour: tuple[TruckPosition, ...]
    rest_stops: tuple[RestStop, ...]


@dataclass(frozen=True, slots=True)
class WeatherPlan:
    """The weather one analysis needs: these cells, from ``start_utc`` to ``end_utc``.

    The browser fetches it from Open-Meteo itself (DEV-35); see ``plan_weather``.
    """

    cells: tuple[LatLon, ...]
    start_utc: datetime
    end_utc: datetime


@dataclass(frozen=True, slots=True)
class _TripPlan:
    """Everything an analysis knows before it has any weather."""

    plans: tuple[_RoutePlan, ...]
    grid: WeatherGridPlan
    weather: WeatherPlan
    warnings: tuple[TripWarning, ...]


def plan_weather(
    request: TripRequest,
    routing: RoutingProvider,
    *,
    weather_location_budget: int,
) -> WeatherPlan:
    """The weather cells and hours ``analyze_trip`` will need for this request.

    Finds the same routes and checkpoints as the analysis, so with the routing
    provider's answers cached (``CachedRoutingProvider``) the analysis that follows
    asks for exactly these cells. Raises ``ProviderError`` when routing fails.
    """
    timer = _StageTimer()
    trip = _plan_trip(request, routing, weather_location_budget, timer)
    logger.info(
        "plan_weather: %d routes, %d weather cells; %s",
        len(trip.plans),
        len(trip.weather.cells),
        timer.summary(),
    )
    return trip.weather


def analyze_trip(
    request: TripRequest,
    routing: RoutingProvider,
    weather: WeatherProvider,
    *,
    weather_location_budget: int,
) -> TripAnalysis:
    """Run the whole analysis for one validated request.

    Raises ``ProviderError`` when routing fails (no route, timeout, outage). A
    weather failure does not raise: the result is returned with every risk Unknown
    and a warning, because the routes themselves are still useful (spec v1.0 §10).
    """
    timer = _StageTimer()
    trip = _plan_trip(request, routing, weather_location_budget, timer)
    plans, grid = trip.plans, trip.grid
    warnings = list(trip.warnings)

    with timer.stage("weather_fetch"):
        forecasts, weather_failure = _fetch_forecasts(trip.weather, weather)
    if weather_failure is not None:
        warnings.append(
            TripWarning(
                WarningCode.WEATHER_UNAVAILABLE,
                Severity.WARNING,
                f"Weather forecasts are unavailable right now "
                f"({_weather_failure_reason(weather_failure)}), so every risk is Unknown. "
                "Routes are shown without a weather comparison; try again later.",
            )
        )

    with timer.stage("risk_and_ranking"):
        checkpoint_results = [
            _assess_checkpoints(plan, grid.checkpoint_cells[r], forecasts, request.load_weight_lb)
            for r, plan in enumerate(plans)
        ]
        summaries = [
            summarize_route([RiskSegment(c.checkpoint.segment_miles, c.risk.overall) for c in cps])
            for cps in checkpoint_results
        ]
        ranking = rank_routes(
            [
                RouteCandidate(p.route.route_id, p.label, p.route.duration_seconds, s)
                for p, s in zip(plans, summaries, strict=True)
            ]
        )
    if weather_failure is None:
        warnings += _missing_forecast_warnings(checkpoint_results)
    warnings += _safety_warnings(plans, summaries, request.include_rest_breaks)

    with timer.stage("corridor"):
        corridor = build_corridor_heatmap(
            grid, forecasts, request.departure, request.load_weight_lb
        )

    with timer.stage("display_lines"):
        rank_of = {c.route_id: n for n, c in enumerate(ranking.ordered, start=1)}
        results = tuple(
            RouteResult(
                route=plan.route,
                label=plan.label,
                rank=rank_of[plan.route.route_id],
                eta_method=plan.eta_method,
                arrival=plan.arrival,
                exceeds_driving_limit=exceeds_driving_limit(plan.route),
                display_line=simplify_line(plan.route.geometry.coordinates),
                summary=summary,
                checkpoints=checkpoints,
                positions_by_hour=plan.positions_by_hour,
                rest_stops=plan.rest_stops,
            )
            for plan, summary, checkpoints in zip(plans, summaries, checkpoint_results, strict=True)
        )

    best = ranking.recommended
    logger.info(
        "analyze_trip: %d routes, %d weather cells, %d checkpoints; %s",
        len(plans),
        len(grid.cells),
        sum(len(p.checkpoints) for p in plans),
        timer.summary(),
    )
    return TripAnalysis(
        request=request,
        routes=results,
        recommendation=Recommendation(best.route_id, best.label, ranking.reason),
        corridor=corridor,
        warnings=tuple(warnings),
    )


def _plan_trip(
    request: TripRequest,
    routing: RoutingProvider,
    weather_location_budget: int,
    timer: "_StageTimer",
) -> _TripPlan:
    """Routes, checkpoints, arrival times and the weather cells, before any weather."""
    warnings: list[TripWarning] = []

    with timer.stage("routes"):
        routes = routing.get_routes(
            request.origin.position,
            request.destination.position,
            request.departure,
            request.load_weight_lb,
        )[:MAX_ROUTES]
    if not routes:
        # Providers raise NoRouteError themselves; an empty list must not slip through.
        raise NoRouteError("No truck route was found between these places")

    if len(routes) < MAX_ROUTES:
        with timer.stage("alternatives"):
            leg = TripLeg(
                request.origin.position,
                request.destination.position,
                request.departure,
                request.load_weight_lb,
            )
            options = add_via_point_alternatives(routes, leg, routing, MAX_ROUTES)
        routes = list(options.routes)
        warnings += _fewer_routes_warnings(len(routes), options.too_short)
    warnings += _source_warnings(routes)

    with timer.stage("checkpoints_and_etas"):
        plans = tuple(_plan_route(route, index, request) for index, route in enumerate(routes))

    with timer.stage("weather_grid"):
        grid = plan_weather_grid(
            routes, [[c.position for c in p.checkpoints] for p in plans], weather_location_budget
        )
    warnings += [TripWarning(WarningCode.WEATHER_GRID, Severity.INFO, w) for w in grid.warnings]

    # The window must reach the latest arrival, rest stops included.
    longest = max(p.travel_seconds for p in plans)
    start, end = forecast_window(request.departure, longest)
    return _TripPlan(plans, grid, WeatherPlan(grid.cells, start, end), tuple(warnings))


def _plan_route(route: Route, index: int, request: TripRequest) -> _RoutePlan:
    timeline = build_timeline(route)
    rest_stops: tuple[RestStop, ...] = ()
    if request.include_rest_breaks:
        timeline, rest_stops = with_rest_stops(timeline)
    checkpoints = place_checkpoints(route, request.checkpoint_interval_miles)
    departure = request.departure
    return _RoutePlan(
        route=route,
        label=f"Route {index + 1}",
        eta_method=timeline.method,
        checkpoints=checkpoints,
        etas=tuple(
            estimate_eta(timeline, departure, float(c.distance_from_start_miles))
            for c in checkpoints
        ),
        arrival=estimate_eta(timeline, departure, route.distance_miles),
        travel_seconds=timeline.total_seconds,
        # Truck markers for the forecast slider (spec v1.1 §C): departure + h hours.
        positions_by_hour=tuple(
            truck_position_at(route, timeline, departure, departure + timedelta(hours=h))
            for h in range(HEATMAP_HOURS + 1)
        ),
        rest_stops=rest_stops,
    )


def _fetch_forecasts(
    plan: WeatherPlan, weather: WeatherProvider
) -> tuple[list[HourlyForecast | None], ProviderError | None]:
    """One forecast (or ``None``) per planned cell, and the error if the fetch failed outright."""
    try:
        by_cell = weather.get_hourly(plan.cells, plan.start_utc, plan.end_utc)
    except ProviderError as exc:
        logger.warning("weather unavailable for the whole analysis: %s", exc)
        return [None] * len(plan.cells), exc
    return [by_cell.get(cell) for cell in plan.cells], None


def _weather_failure_reason(error: ProviderError) -> str:
    """The kind of weather failure, in words of our own (never the provider's text).

    Shown to the user, and the only clue on a host whose logs are hard to reach (DEV-35).
    """
    if isinstance(error, RateLimitedError):
        return "the weather service's usage limit has been reached"
    if isinstance(error, ProviderTimeoutError):
        return "the weather service did not answer in time"
    if isinstance(error, ProviderUnavailableError):
        return "the weather service could not be reached"
    return "the weather service sent an answer that could not be used"


def _assess_checkpoints(
    plan: _RoutePlan,
    cell_indexes: Sequence[int],
    forecasts: Sequence[HourlyForecast | None],
    load_weight_lb: float,
) -> tuple[CheckpointResult, ...]:
    results = []
    for checkpoint, eta, cell in zip(plan.checkpoints, plan.etas, cell_indexes, strict=True):
        forecast = forecasts[cell]
        sample = _NO_WEATHER if forecast is None else sample_forecast(forecast, eta)
        results.append(
            CheckpointResult(checkpoint, eta, sample, assess_weather(sample, load_weight_lb))
        )
    return tuple(results)


def _fewer_routes_warnings(count: int, too_short: bool) -> list[TripWarning]:
    """Spec v1.1 §A: say how many routes there are, never pad the list."""
    if count >= MAX_ROUTES:
        return []
    options = "1 route option" if count == 1 else f"{count} route options"
    reason = (
        "the trip is too short to search for alternative routes"
        if too_short
        else "no other distinct truck route was found"
    )
    return [
        TripWarning(
            WarningCode.FEWER_ROUTES, Severity.WARNING, f"Only {options} available; {reason}"
        )
    ]


def _source_warnings(routes: Sequence[Route]) -> list[TripWarning]:
    if any(route.source is RouteSource.DEV_FIXTURE for route in routes):
        return [TripWarning(WarningCode.DEV_FIXTURE, Severity.WARNING, DEV_FIXTURE_WARNING)]
    return []


def _missing_forecast_warnings(
    checkpoint_results: Sequence[Sequence[CheckpointResult]],
) -> list[TripWarning]:
    unknown = sum(1 for cps in checkpoint_results for c in cps if c.risk.overall is None)
    if unknown == 0:
        return []
    total = sum(len(cps) for cps in checkpoint_results)
    return [
        TripWarning(
            WarningCode.MISSING_FORECAST,
            Severity.WARNING,
            f"{unknown} of {total} checkpoints have no forecast for their arrival time; "
            "their miles are counted as Unknown, never as Low",
        )
    ]


def _safety_warnings(
    plans: Sequence[_RoutePlan], summaries: Sequence[RouteSummary], include_rest_breaks: bool
) -> list[TripWarning]:
    warnings = []
    if all(s.has_no_travel for s in summaries):
        warnings.append(
            TripWarning(
                WarningCode.ALL_ROUTES_NO_TRAVEL,
                Severity.DANGER,
                f"Every route crosses {RiskLevel.NO_TRAVEL.label} conditions at the expected "
                "arrival times. The ranking still follows the rules, but no route is safe "
                "for this departure; consider a different departure time.",
            )
        )
    long_routes = [p.label for p in plans if exceeds_driving_limit(p.route)]
    if long_routes:
        timing = (
            "Arrival times include approximate rest breaks: 30 minutes after 8 hours of "
            "driving and 10 hours after 11. This approximates the US hours-of-service "
            "rules; it is not a compliance plan."
            if include_rest_breaks
            else "Arrival times assume continuous driving, without the rest breaks drivers "
            "are required to take."
        )
        warnings.append(
            TripWarning(
                WarningCode.DRIVING_LIMIT,
                Severity.INFO,
                f"{', '.join(long_routes)} {'needs' if len(long_routes) == 1 else 'need'} "
                f"more than 11 hours of driving. {timing}",
            )
        )
    return warnings


class _StageTimer:
    """Wall-clock time per stage, logged once per analysis (spec v1.1 §I)."""

    def __init__(self) -> None:
        self._ms: dict[str, float] = {}

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        start = time.perf_counter()
        try:
            yield
        finally:
            self._ms[name] = (time.perf_counter() - start) * 1000

    def summary(self) -> str:
        total = sum(self._ms.values())
        stages = ", ".join(f"{name}={ms:.0f}ms" for name, ms in self._ms.items())
        return f"{stages}, total={total:.0f}ms"
