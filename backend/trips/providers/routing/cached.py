"""Keeps a routing provider's answers for a few minutes.

The browser fetches the weather itself (DEV-35), so one analysis makes two requests:
``POST /api/trips/weather-plan/`` finds the routes and the weather cells along them,
then ``POST /api/trips/analyze/`` finds them again and scores them. The second request
must get the same routes, or the forecasts the browser fetched would be for other
cells. Keeping the routes also spares the routing provider a second call, and a
repeated trip within the time limit costs nothing.

Only successful answers are kept: a failure is retried on the next request.
"""

from datetime import UTC, datetime
from typing import Protocol, TypeGuard

from trips.domain.models import LatLon, Route
from trips.providers.routing.base import RoutingProvider

# Long enough to cover the browser's weather fetch between the two requests, short
# enough that traffic-aware travel times stay current.
ROUTE_CACHE_TTL_SECONDS = 10 * 60


class RouteCache(Protocol):
    """The part of Django's cache API this wrapper uses."""

    def get(self, key: str, default: object = None) -> object: ...

    def set(self, key: str, value: object, timeout: float | None) -> object: ...


class CachedRoutingProvider:
    """``RoutingProvider`` that answers repeated requests from a cache."""

    def __init__(
        self,
        inner: RoutingProvider,
        cache: RouteCache,
        *,
        namespace: str,
        ttl_seconds: float = ROUTE_CACHE_TTL_SECONDS,
    ) -> None:
        self._inner = inner
        self._cache = cache
        self._namespace = namespace
        self._ttl_seconds = ttl_seconds

    @property
    def inner(self) -> RoutingProvider:
        """The provider asked when the cache has no answer."""
        return self._inner

    def get_routes(
        self,
        origin: LatLon,
        destination: LatLon,
        departure_utc: datetime,
        load_weight_lb: float,
        via: LatLon | None = None,
    ) -> list[Route]:
        key = self._key(origin, destination, departure_utc, load_weight_lb, via)
        hit = self._cache.get(key)
        if _is_route_list(hit):
            return list(hit)
        routes = self._inner.get_routes(origin, destination, departure_utc, load_weight_lb, via)
        self._cache.set(key, tuple(routes), self._ttl_seconds)
        return routes

    def _key(
        self,
        origin: LatLon,
        destination: LatLon,
        departure_utc: datetime,
        load_weight_lb: float,
        via: LatLon | None,
    ) -> str:
        # The same instant written with another UTC offset is the same request.
        departure = departure_utc.astimezone(UTC).isoformat()
        via_part = "-" if via is None else f"{via.lat},{via.lon}"
        return (
            f"routes:v1:{self._namespace}:{origin.lat},{origin.lon}:"
            f"{destination.lat},{destination.lon}:{departure}:{load_weight_lb!r}:{via_part}"
        )


def _is_route_list(value: object) -> TypeGuard[tuple[Route, ...]]:
    return isinstance(value, tuple) and all(isinstance(r, Route) for r in value)
