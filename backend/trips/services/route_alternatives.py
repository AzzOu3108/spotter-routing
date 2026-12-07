"""Fill up to 3 routes with real via-point routes when the provider returns fewer.

Spec v1.1 §A (IMPLEMENTATION DECISION). The routing provider is asked for a route
through a point on each side of the fastest route; both requests run in parallel.
A side that fails (no route, timeout, a via-point in water) is logged and skipped:
the routes already found are still a useful answer. Accepted routes are renumbered
after the provider's and always labelled ``via_point_alternative``.
"""

import logging
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import datetime

from trips.domain.alternatives import (
    ViaPoint,
    judge_alternative,
    too_short_for_alternatives,
    via_points,
)
from trips.domain.models import LatLon, Route, RouteSource
from trips.domain.timezones import us_timezone_at
from trips.providers.errors import ProviderError
from trips.providers.routing.base import RoutingProvider

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class RouteOptions:
    """The routes to analyse; ``too_short`` is set when the search was skipped."""

    routes: tuple[Route, ...]
    too_short: bool = False


@dataclass(frozen=True, slots=True)
class TripLeg:
    """What the provider needs to route the trip again through a via-point."""

    origin: LatLon
    destination: LatLon
    departure: datetime
    load_weight_lb: float


def add_via_point_alternatives(
    routes: Sequence[Route], trip: TripLeg, routing: RoutingProvider, wanted: int
) -> RouteOptions:
    """``routes`` plus accepted via-point routes, up to ``wanted`` in total.

    No extra request is made when the provider already returned enough routes.
    """
    if len(routes) >= wanted or not routes:
        return RouteOptions(tuple(routes))
    fastest = min(routes, key=lambda route: route.duration_seconds)
    if too_short_for_alternatives(fastest):
        return RouteOptions(tuple(routes), too_short=True)

    candidates = [via for via in via_points(fastest, trip.origin, trip.destination) if _in_us(via)]
    if not candidates:
        return RouteOptions(tuple(routes))
    with ThreadPoolExecutor(max_workers=len(candidates)) as pool:
        futures = [pool.submit(_route_through, via, trip, routing) for via in candidates]
        found = [(via, future.result()) for via, future in zip(candidates, futures, strict=True)]

    kept = list(routes)
    for via, candidate in found:
        if candidate is None or len(kept) >= wanted:
            continue
        rejection = judge_alternative(candidate, kept, fastest)
        if rejection is not None:
            logger.info("via-point route on the %s side rejected: %s", via.side, rejection)
            continue
        kept.append(
            replace(
                candidate,
                route_id=f"route_{len(kept) + 1}",
                source=RouteSource.VIA_POINT_ALTERNATIVE,
            )
        )
    return RouteOptions(tuple(kept))


def _in_us(via: ViaPoint) -> bool:
    if us_timezone_at(via.position) is None:
        logger.info("via-point on the %s side is outside the US; skipped", via.side)
        return False
    return True


def _route_through(via: ViaPoint, trip: TripLeg, routing: RoutingProvider) -> Route | None:
    """The provider's first route through ``via``, or ``None`` if it has none."""
    try:
        routes = routing.get_routes(
            trip.origin, trip.destination, trip.departure, trip.load_weight_lb, via=via.position
        )
    except ProviderError as exc:
        logger.warning("no via-point route on the %s side: %s", via.side, exc)
        return None
    return routes[0] if routes else None
