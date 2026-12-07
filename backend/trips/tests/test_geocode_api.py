"""Tests for GET /api/geocode/ and the place suggestion service (DEV-19)."""

from collections.abc import Iterator

import pytest
from django.core.cache import caches
from django.test import override_settings
from rest_framework.test import APIClient

from trips.domain.models import LatLon, Place
from trips.providers.errors import (
    BadResponseError,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
)
from trips.services.places import suggest_places

URL = "/api/geocode/"


class CountingProvider:
    """A GeocodingProvider that returns fixed places (or raises) and counts calls."""

    def __init__(self, places: list[Place] | None = None, error: ProviderError | None = None):
        self.places = places or []
        self.error = error
        self.queries: list[tuple[str, int]] = []

    def search(self, query: str, limit: int) -> list[Place]:
        self.queries.append((query, limit))
        if self.error is not None:
            raise self.error
        return self.places[:limit]


@pytest.fixture(autouse=True)
def fresh_cache() -> Iterator[None]:
    caches["default"].clear()
    yield
    caches["default"].clear()


@pytest.fixture
def client() -> APIClient:
    return APIClient()


def _use(monkeypatch: pytest.MonkeyPatch, provider: CountingProvider) -> CountingProvider:
    monkeypatch.setattr("trips.api.views.get_geocoding_provider", lambda: provider)
    return provider


# --- With the dev fixture geocoder --------------------------------------------------------


@override_settings(ROUTING_PROVIDER="fixture", DEBUG=True)
def test_chicago_query_returns_places_with_the_chicago_time_zone(client: APIClient) -> None:
    response = client.get(URL, {"q": "Chicago"})

    assert response.status_code == 200
    (place,) = response.json()["results"]
    assert place["label"] == "Chicago, IL"
    assert place["state"] == "IL"
    assert place["timezone"] == "America/Chicago"
    assert (place["lat"], place["lon"]) == (41.8781, -87.6298)
    assert len(place["id"]) == 16


@override_settings(ROUTING_PROVIDER="fixture", DEBUG=True)
def test_ambiguous_name_gets_one_suggestion_per_state_with_its_zone(client: APIClient) -> None:
    results = client.get(URL, {"q": "  spring  "}).json()["results"]
    assert [(r["label"], r["timezone"]) for r in results] == [
        ("Springfield, IL", "America/Chicago"),
        ("Springfield, MO", "America/Chicago"),
        ("Springfield, MA", "America/New_York"),
    ]


@override_settings(ROUTING_PROVIDER="fixture", DEBUG=True)
def test_ids_are_stable_across_requests(client: APIClient) -> None:
    first = client.get(URL, {"q": "Denver"}).json()["results"][0]["id"]
    caches["default"].clear()
    assert client.get(URL, {"q": "Denver"}).json()["results"][0]["id"] == first


# --- Query validation ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({}, "Enter a place to search for"),
        ({"q": ""}, "Enter a place to search for"),
        ({"q": "     "}, "Enter a place to search for"),
        ({"q": "ab"}, "Enter at least 3 characters"),
        ({"q": "  ab  "}, "Enter at least 3 characters"),
        ({"q": "x" * 101}, "Enter at most 100 characters"),
        ({"q": "!!!"}, "not only symbols"),
        ({"q": " .,-/ #"}, "not only symbols"),
    ],
)
def test_invalid_queries_get_400_without_calling_the_provider(
    client: APIClient, monkeypatch: pytest.MonkeyPatch, params: dict[str, str], message: str
) -> None:
    provider = _use(monkeypatch, CountingProvider())
    response = client.get(URL, params)

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "invalid_request"
    assert message in error["message"]
    assert message in error["fields"]["q"][0]
    assert provider.queries == []


def test_query_of_exactly_100_characters_is_accepted(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _use(monkeypatch, CountingProvider())
    assert client.get(URL, {"q": "a" * 100}).status_code == 200
    assert provider.queries == [("a" * 100, 5)]


def test_query_is_trimmed_and_whitespace_collapsed_before_the_provider(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _use(monkeypatch, CountingProvider())
    client.get(URL, {"q": "  St.   Louis \t MO "})
    assert provider.queries == [("St. Louis MO", 5)]


# --- Caching ------------------------------------------------------------------------------


def test_repeated_queries_are_served_from_the_cache(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    provider = _use(
        monkeypatch, CountingProvider([Place("Denver, CO", "CO", LatLon(39.74, -104.99))])
    )
    first = client.get(URL, {"q": "Denver"}).json()
    for variant in ("denver", "  DENVER ", "Denver"):
        assert client.get(URL, {"q": variant}).json() == first
    assert len(provider.queries) == 1


def test_empty_results_are_cached_too(client: APIClient, monkeypatch: pytest.MonkeyPatch) -> None:
    provider = _use(monkeypatch, CountingProvider([]))
    client.get(URL, {"q": "Nowhereville"})
    assert client.get(URL, {"q": "Nowhereville"}).json() == {"results": []}
    assert len(provider.queries) == 1


# --- US only --------------------------------------------------------------------------------


def test_places_outside_the_us_are_dropped(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use(
        monkeypatch,
        CountingProvider(
            [
                Place("Toronto, ON", "ON", LatLon(43.6532, -79.3832)),
                Place("Detroit, MI", "MI", LatLon(42.3314, -83.0458)),
                Place("Windsor, ON", "ON", LatLon(42.3149, -83.0364)),
            ]
        ),
    )
    results = client.get(URL, {"q": "border towns"}).json()["results"]
    assert [(r["label"], r["timezone"]) for r in results] == [("Detroit, MI", "America/Detroit")]


# --- Provider failures --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (
            RateLimitedError("Routing provider quota exceeded or API key rejected"),
            503,
            "provider_unavailable",
        ),
        (ProviderUnavailableError("TomTom could not be reached"), 503, "provider_unavailable"),
        (ProviderTimeoutError("TomTom did not answer in time"), 503, "provider_unavailable"),
        (BadResponseError("TomTom geocoding response has no results list"), 502, "provider_error"),
    ],
)
def test_provider_failures_map_to_clear_errors_and_are_not_cached(
    client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
    error: ProviderError,
    status: int,
    code: str,
) -> None:
    provider = _use(monkeypatch, CountingProvider(error=error))
    response = client.get(URL, {"q": "Chicago"})

    assert response.status_code == status
    body = response.json()["error"]
    assert body["code"] == code
    if status == 502:
        assert "results list" not in body["message"]  # details stay in the log
    client.get(URL, {"q": "Chicago"})
    assert len(provider.queries) == 2


def test_only_get_is_allowed(client: APIClient) -> None:
    assert client.post(URL, {"q": "Chicago"}, format="json").status_code == 405


def test_service_normalises_the_query_itself() -> None:
    # The service is also called without the API serializer (by other use cases).
    provider = CountingProvider([])
    suggest_places("  Kansas 	 City ", provider, caches["default"])
    suggest_places("kansas city", provider, caches["default"])
    assert provider.queries == [("Kansas City", 5)]
