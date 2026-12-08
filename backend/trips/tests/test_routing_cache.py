"""Tests for the routing provider's short cache (DEV-35)."""

from datetime import UTC, datetime, timedelta, timezone

import pytest
from django.core.cache import caches

from trips.domain.models import LatLon, Route
from trips.providers.errors import NoRouteError, ProviderUnavailableError
from trips.providers.routing.cached import ROUTE_CACHE_TTL_SECONDS, CachedRoutingProvider
from trips.providers.routing.fixture import FixtureRoutingProvider

CHICAGO = LatLon(41.8781, -87.6298)
DENVER = LatLon(39.7392, -104.9903)
OMAHA = LatLon(41.2565, -95.9345)
DEPARTURE = datetime(2026, 12, 8, 14, tzinfo=UTC)


class CountingRouting:
    """The fixture's routes, or ``error``; counts every call."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[object, ...]] = []

    def get_routes(
        self,
        origin: LatLon,
        destination: LatLon,
        departure_utc: datetime,
        load_weight_lb: float,
        via: LatLon | None = None,
    ) -> list[Route]:
        self.calls.append((origin, destination, departure_utc, load_weight_lb, via))
        if self.error is not None:
            raise self.error
        # The fixture has no via-point routes; the plain routes stand in for them.
        return FixtureRoutingProvider().get_routes(origin, destination, departure_utc, 1)


class DictCache:
    def __init__(self) -> None:
        self.data: dict[str, object] = {}
        self.timeouts: list[float | None] = []

    def get(self, key: str, default: object = None) -> object:
        return self.data.get(key, default)

    def set(self, key: str, value: object, timeout: float | None) -> None:
        self.data[key] = value
        self.timeouts.append(timeout)


def _cached(inner: CountingRouting, cache: DictCache | None = None) -> CachedRoutingProvider:
    return CachedRoutingProvider(inner, cache or DictCache(), namespace="test")


def test_a_repeated_request_is_answered_from_the_cache() -> None:
    inner = CountingRouting()
    routing = _cached(inner)

    first = routing.get_routes(CHICAGO, DENVER, DEPARTURE, 35000)
    second = routing.get_routes(CHICAGO, DENVER, DEPARTURE, 35000)

    assert len(inner.calls) == 1
    assert second == first
    assert len(first) == 3


def test_answers_are_kept_for_ten_minutes() -> None:
    cache = DictCache()
    _cached(CountingRouting(), cache).get_routes(CHICAGO, DENVER, DEPARTURE, 35000)

    assert cache.timeouts == [ROUTE_CACHE_TTL_SECONDS]
    assert ROUTE_CACHE_TTL_SECONDS == 600


def test_the_same_instant_in_another_offset_is_the_same_request() -> None:
    inner = CountingRouting()
    routing = _cached(inner)
    chicago_time = DEPARTURE.astimezone(timezone(timedelta(hours=-6)))

    routing.get_routes(CHICAGO, DENVER, DEPARTURE, 35000)
    routing.get_routes(CHICAGO, DENVER, chicago_time, 35000)

    assert len(inner.calls) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"departure_utc": DEPARTURE + timedelta(hours=1)},
        {"load_weight_lb": 35001},
        {"via": OMAHA},
        {"origin": LatLon(41.8782, -87.6298)},
        {"destination": LatLon(39.7392, -104.9904)},
    ],
)
def test_any_other_input_is_a_new_request(change: dict[str, object]) -> None:
    inner = CountingRouting()
    routing = _cached(inner)
    base: dict[str, object] = {
        "origin": CHICAGO,
        "destination": DENVER,
        "departure_utc": DEPARTURE,
        "load_weight_lb": 35000,
        "via": None,
    }

    routing.get_routes(**base)  # type: ignore[arg-type]
    routing.get_routes(**{**base, **change})  # type: ignore[arg-type]

    assert len(inner.calls) == 2


def test_namespaces_do_not_share_answers() -> None:
    cache, inner = DictCache(), CountingRouting()

    CachedRoutingProvider(inner, cache, namespace="a").get_routes(CHICAGO, DENVER, DEPARTURE, 1)
    CachedRoutingProvider(inner, cache, namespace="b").get_routes(CHICAGO, DENVER, DEPARTURE, 1)

    assert len(inner.calls) == 2


@pytest.mark.parametrize(
    "error", [NoRouteError("no route"), ProviderUnavailableError("down")], ids=str
)
def test_failures_are_not_kept(error: Exception) -> None:
    inner = CountingRouting(error)
    cache = DictCache()
    routing = _cached(inner, cache)

    for _ in range(2):
        with pytest.raises(type(error)):
            routing.get_routes(CHICAGO, DENVER, DEPARTURE, 35000)

    assert len(inner.calls) == 2
    assert cache.data == {}


def test_a_cached_value_that_is_not_routes_is_ignored() -> None:
    cache, inner = DictCache(), CountingRouting()
    routing = _cached(inner, cache)
    routing.get_routes(CHICAGO, DENVER, DEPARTURE, 35000)
    (key,) = cache.data
    cache.data[key] = ("not a route",)

    routes = routing.get_routes(CHICAGO, DENVER, DEPARTURE, 35000)

    assert len(inner.calls) == 2
    assert all(isinstance(r, Route) for r in routes)


def test_changing_a_returned_list_does_not_change_the_cache() -> None:
    routing = _cached(CountingRouting())

    routing.get_routes(CHICAGO, DENVER, DEPARTURE, 35000).clear()

    assert len(routing.get_routes(CHICAGO, DENVER, DEPARTURE, 35000)) == 3


def test_routes_survive_djangos_cache() -> None:
    # LocMemCache pickles values: routes must come back whole and equal.
    cache = caches["default"]
    cache.clear()
    inner = CountingRouting()
    routing = CachedRoutingProvider(inner, cache, namespace="test")
    try:
        first = routing.get_routes(CHICAGO, DENVER, DEPARTURE, 35000)
        second = routing.get_routes(CHICAGO, DENVER, DEPARTURE, 35000)
    finally:
        cache.clear()

    assert len(inner.calls) == 1
    assert second == first
