"""Tests for the DEV FIXTURE providers (DEV-15) and the provider factory (DEV-15, DEV-17)."""

from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings

from trips.domain.checkpoints import place_checkpoints
from trips.domain.eta import EtaMethod, build_timeline
from trips.domain.geo import haversine_miles
from trips.domain.models import LatLon, Route, RouteSource
from trips.providers.errors import NoRouteError, ProviderError
from trips.providers.factory import get_geocoding_provider, get_routing_provider
from trips.providers.geocoding.fixture import FIXTURE_PLACES, FixtureGeocodingProvider
from trips.providers.geocoding.tomtom import TomTomGeocodingProvider
from trips.providers.routing.cached import CachedRoutingProvider
from trips.providers.routing.fixture import (
    MATCH_RADIUS_MILES,
    NO_FIXTURE_MESSAGE,
    RECORDED_TRIPS,
    FixtureRoutingProvider,
)
from trips.providers.routing.tomtom import TomTomRoutingProvider

CHICAGO = LatLon(41.8781, -87.6298)
DENVER = LatLon(39.7392, -104.9903)
MILWAUKEE = LatLon(43.0389, -87.9065)
SPRINGFIELD_MO = LatLon(37.215521, -93.292361)
DEPARTURE = datetime(2026, 12, 8, 14, 0, tzinfo=UTC)
LOAD_LB = 35_000


def _routes(origin: LatLon, destination: LatLon, via: LatLon | None = None) -> list[Route]:
    return FixtureRoutingProvider().get_routes(origin, destination, DEPARTURE, LOAD_LB, via=via)


# --- Routing fixture --------------------------------------------------------------------------


def test_chicago_to_denver_returns_three_labelled_routes() -> None:
    routes = _routes(CHICAGO, DENVER)

    assert [r.route_id for r in routes] == ["route_1", "route_2", "route_3"]
    assert all(r.source is RouteSource.DEV_FIXTURE for r in routes)
    assert all(len(r.geometry.coordinates) > 1000 for r in routes)
    assert round(routes[0].distance_miles, 1) == 1005.6  # 1,618,405 m recorded
    assert routes[0].duration_seconds == 50_852
    assert routes[0].geometry.coordinates[-1] == LatLon(39.7392, -104.99027)


def test_fixture_routes_run_through_the_domain_pipeline() -> None:
    for route in _routes(CHICAGO, DENVER):
        checkpoints = place_checkpoints(route, 50)
        assert sum(c.segment_miles for c in checkpoints) == Decimal(str(route.distance_miles))
        assert build_timeline(route).method is EtaMethod.PROVIDER_SECTIONS


def test_chicago_to_milwaukee_is_recorded_too() -> None:
    assert len(_routes(CHICAGO, MILWAUKEE)) == 3


def test_nearby_geocoded_points_still_match_the_recording() -> None:
    # TomTom's geocoded "Chicago, IL" is about 0.4 mi from the recorded route start.
    geocoded_chicago = LatLon(41.883229, -87.632398)
    assert len(_routes(geocoded_chicago, DENVER)) == 3


def test_points_outside_the_match_radius_are_refused() -> None:
    # About 21 miles north of the recorded Chicago start.
    far_from_chicago = LatLon(42.18, -87.6298)
    assert haversine_miles(far_from_chicago, CHICAGO) > MATCH_RADIUS_MILES
    with pytest.raises(NoRouteError, match=f"^{NO_FIXTURE_MESSAGE}$"):
        _routes(far_from_chicago, DENVER)


@pytest.mark.parametrize(
    ("origin", "destination"),
    [(DENVER, CHICAGO), (CHICAGO, SPRINGFIELD_MO), (SPRINGFIELD_MO, DENVER)],
    ids=["reverse-direction", "unrecorded-destination", "unrecorded-origin"],
)
def test_unrecorded_pairs_are_refused_never_invented(origin: LatLon, destination: LatLon) -> None:
    with pytest.raises(NoRouteError, match=f"^{NO_FIXTURE_MESSAGE}$"):
        _routes(origin, destination)


def test_via_routes_are_not_recorded() -> None:
    with pytest.raises(NoRouteError, match="through a via point"):
        _routes(CHICAGO, DENVER, via=MILWAUKEE)


def test_naive_departure_is_rejected() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        FixtureRoutingProvider().get_routes(CHICAGO, DENVER, datetime(2026, 12, 8, 8), LOAD_LB)


def test_callers_cannot_change_the_cached_recording() -> None:
    routes = _routes(CHICAGO, DENVER)
    routes.clear()
    assert len(_routes(CHICAGO, DENVER)) == 3


def test_missing_recording_is_a_provider_error(tmp_path: Path) -> None:
    provider = FixtureRoutingProvider(fixture_dir=tmp_path)
    with pytest.raises(ProviderError, match="cannot read dev fixture"):
        provider.get_routes(CHICAGO, DENVER, DEPARTURE, LOAD_LB)


def test_every_recorded_trip_can_be_picked_in_the_fixture_geocoder() -> None:
    for trip in RECORDED_TRIPS:
        for end in (trip.origin, trip.destination):
            assert any(haversine_miles(end, p.position) < 1 for p in FIXTURE_PLACES)


# --- Geocoding fixture --------------------------------------------------------------------------


def _labels(query: str, limit: int = 10) -> list[str]:
    return [p.label for p in FixtureGeocodingProvider().search(query, limit)]


def test_search_matches_the_start_of_the_label_ignoring_case_and_spaces() -> None:
    assert _labels("  CHIcago ") == ["Chicago, IL"]
    assert _labels("springfield,   m") == ["Springfield, MO", "Springfield, MA"]


def test_ambiguous_name_returns_every_state() -> None:
    assert _labels("Spring") == ["Springfield, IL", "Springfield, MO", "Springfield, MA"]
    assert _labels("Spring", limit=2) == ["Springfield, IL", "Springfield, MO"]


@pytest.mark.parametrize("query", ["", "   ", "Paris", "cago"])
def test_no_match_returns_nothing(query: str) -> None:
    assert _labels(query) == []


def test_limit_must_be_positive() -> None:
    with pytest.raises(ValueError, match="limit"):
        FixtureGeocodingProvider().search("Chicago", 0)


# --- Factory --------------------------------------------------------------------------------


@override_settings(ROUTING_PROVIDER="fixture", DEBUG=True)
def test_factory_returns_fixture_providers_in_debug() -> None:
    routing = get_routing_provider()
    assert isinstance(routing, CachedRoutingProvider)
    assert isinstance(routing.inner, FixtureRoutingProvider)
    assert isinstance(get_geocoding_provider(), FixtureGeocodingProvider)


@override_settings(ROUTING_PROVIDER="fixture", DEBUG=False)
def test_factory_refuses_fixture_when_debug_is_off() -> None:
    with pytest.raises(ImproperlyConfigured, match="DEBUG off"):
        get_routing_provider()
    with pytest.raises(ImproperlyConfigured, match="DEBUG off"):
        get_geocoding_provider()


@override_settings(ROUTING_PROVIDER="tomtom", ROUTING_API_KEY="test-key", DEBUG=False)
def test_factory_returns_tomtom_providers() -> None:
    routing = get_routing_provider()
    assert isinstance(routing, CachedRoutingProvider)
    assert isinstance(routing.inner, TomTomRoutingProvider)
    assert isinstance(get_geocoding_provider(), TomTomGeocodingProvider)


@override_settings(ROUTING_PROVIDER="tomtom", ROUTING_API_KEY="", DEBUG=False)
def test_factory_refuses_tomtom_without_a_key() -> None:
    with pytest.raises(ImproperlyConfigured, match="ROUTING_API_KEY must be set"):
        get_routing_provider()


@override_settings(ROUTING_PROVIDER="osrm", DEBUG=True)
def test_factory_refuses_an_unknown_provider() -> None:
    with pytest.raises(
        ImproperlyConfigured, match="No routing adapter for ROUTING_PROVIDER='osrm'"
    ):
        get_routing_provider()
    with pytest.raises(ImproperlyConfigured, match="No geocoding adapter"):
        get_geocoding_provider()
