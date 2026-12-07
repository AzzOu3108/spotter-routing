"""Turns a TomTom Routing API ``calculateRoute`` response into domain routes.

Pure parsing, no HTTP: the TomTom adapter and the dev fixture (which replays recorded
TomTom responses) share it, so the fixture exercises the real parsing code.
The response's shape is checked here, at the system boundary: anything unexpected
raises ``ProviderError`` instead of a ``KeyError`` deep in the analysis.
"""

import logging
import math
from collections.abc import Iterator

from trips.domain.errors import DomainError
from trips.domain.geo import build_route_geometry
from trips.domain.models import LatLon, Route, RouteSection, RouteSource
from trips.providers.errors import NoRouteError, ProviderError

METERS_PER_MILE = 1609.344
NO_ROUTE_MESSAGE = "The routing provider found no route between these places"

logger = logging.getLogger(__name__)


def parse_routes(payload: object, source: RouteSource) -> list[Route]:
    """All routes in the response, in the provider's order, as ``route_1``, ``route_2``...

    Distance and duration come from each route's ``summary`` (the provider is the
    authority for route length); the geometry joins the points of every leg. When a
    route has ``progress`` entries, they become its sections, so ETAs follow the
    provider's slow and fast stretches (spec v1.0 §5).
    """
    raw_routes = _list(payload, "routes")
    if not raw_routes:
        raise NoRouteError(NO_ROUTE_MESSAGE)
    return [
        _parse_route(raw, f"route_{number}", source)
        for number, raw in enumerate(raw_routes, start=1)
    ]


def _parse_route(raw: object, route_id: str, source: RouteSource) -> Route:
    summary = _field(raw, "summary")
    distance_miles = _number(summary, "lengthInMeters") / METERS_PER_MILE
    duration_seconds = _number(summary, "travelTimeInSeconds")
    try:
        coordinates = [
            LatLon(_number(point, "latitude"), _number(point, "longitude"))
            for leg in _list(raw, "legs")
            for point in _list(leg, "points")
        ]
        return Route(
            route_id=route_id,
            geometry=build_route_geometry(coordinates, distance_miles),
            distance_miles=distance_miles,
            duration_seconds=duration_seconds,
            source=source,
            sections=_sections(raw, route_id),
        )
    except DomainError as exc:
        raise ProviderError(f"TomTom returned an unusable route ({route_id}): {exc}") from exc


def _sections(raw: object, route_id: str) -> tuple[RouteSection, ...]:
    """Sections between consecutive ``progress`` entries; empty if there are none.

    IMPLEMENTATION DECISION: progress only refines ETAs, so a malformed progress list
    is logged and dropped (ETAs then fall back to distance-weighted time) instead of
    failing the whole analysis.
    """
    if not isinstance(raw, dict) or "progress" not in raw:
        return ()
    try:
        return tuple(_progress_sections(raw["progress"]))
    except (ProviderError, DomainError) as exc:
        logger.warning("route %s has unusable TomTom progress (%s); ignoring it", route_id, exc)
        return ()


def _progress_sections(progress: object) -> Iterator[RouteSection]:
    """Differences between consecutive cumulative (distance, time) progress entries."""
    if not isinstance(progress, list):
        raise ProviderError("TomTom response field 'progress' must be a list")
    previous_meters = previous_seconds = 0.0
    for entry in progress:
        meters = _number(entry, "distanceInMeters")
        seconds = _number(entry, "travelTimeInSeconds")
        if (meters, seconds) != (previous_meters, previous_seconds):
            yield RouteSection(
                distance_miles=(meters - previous_meters) / METERS_PER_MILE,
                duration_seconds=seconds - previous_seconds,
            )
        previous_meters, previous_seconds = meters, seconds


def _field(obj: object, key: str) -> object:
    if not isinstance(obj, dict) or key not in obj:
        raise ProviderError(f"TomTom response is missing '{key}'")
    return obj[key]


def _list(obj: object, key: str) -> list[object]:
    value = _field(obj, key)
    if not isinstance(value, list):
        raise ProviderError(f"TomTom response field '{key}' must be a list")
    return value


def _number(obj: object, key: str) -> float:
    value = _field(obj, key)
    # bool is a subclass of int, but a JSON true is not a number.
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise ProviderError(f"TomTom response field '{key}' must be a finite number")
    return float(value)
