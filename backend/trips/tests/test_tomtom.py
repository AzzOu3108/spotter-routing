"""Tests for the TomTom routing and geocoding adapters (DEV-17).

No live calls: the session is fake and answers with the responses recorded during
the DEV-16 spike and on 2026-12-07 (``fixtures/providers/tomtom/``).
"""

import copy
import gzip
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import requests

from trips.domain.models import LatLon, RouteSource
from trips.providers.errors import (
    BadResponseError,
    NoRouteError,
    ProviderError,
    ProviderUnavailableError,
    RateLimitedError,
)
from trips.providers.geocoding.tomtom import TomTomGeocodingProvider
from trips.providers.routing.tomtom import TomTomRoutingProvider
from trips.providers.routing.tomtom_parser import METERS_PER_MILE
from trips.providers.tomtom_client import QUOTA_MESSAGE, TomTomClient

RECORDINGS = Path(__file__).parent / "fixtures" / "providers" / "tomtom"
API_KEY = "test-tomtom-key-9f3a"
CHICAGO = LatLon(41.8781, -87.6298)
DENVER = LatLon(39.7392, -104.9903)
MILWAUKEE = LatLon(43.0389, -87.9065)
ROCKFORD = LatLon(42.2711, -89.094)
DEPARTURE = datetime(2026, 12, 8, 8, 0, tzinfo=timezone(timedelta(hours=-6)))
LOAD_LB = 35_000


def _recording(name: str) -> object:
    if (RECORDINGS / f"{name}.json").exists():
        return json.loads((RECORDINGS / f"{name}.json").read_text(encoding="utf-8"))
    with gzip.open(RECORDINGS / f"{name}.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


class FakeResponse:
    def __init__(self, status: int, body: object = None) -> None:
        self.status_code = status
        self._body = body
        self.headers: dict[str, str] = {}

    def json(self) -> object:
        if self._body is None:
            raise ValueError("no JSON body")
        return copy.deepcopy(self._body)


class FakeSession:
    def __init__(self, *outcomes: object) -> None:
        self._outcomes = list(outcomes)
        self.calls: list[tuple[str, list[tuple[str, str]]]] = []

    def get(self, url: str, params: list[tuple[str, str]], timeout: float) -> object:
        self.calls.append((url, list(params)))
        outcome = self._outcomes.pop(0) if len(self._outcomes) > 1 else self._outcomes[0]
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("trips.providers.http.time.sleep", lambda seconds: None)


def _client(session: FakeSession) -> TomTomClient:
    return TomTomClient(session, API_KEY)  # type: ignore[arg-type]


def _routing(*outcomes: object) -> tuple[TomTomRoutingProvider, FakeSession]:
    session = FakeSession(*outcomes)
    return TomTomRoutingProvider(_client(session)), session


def _geocoding(*outcomes: object) -> tuple[TomTomGeocodingProvider, FakeSession]:
    session = FakeSession(*outcomes)
    return TomTomGeocodingProvider(_client(session)), session


# --- Routing: request -----------------------------------------------------------------------


def test_routing_request_asks_for_truck_routes_with_the_load_in_kg() -> None:
    provider, session = _routing(
        FakeResponse(200, _recording("tomtom_chi_den_truck_alt2_progress"))
    )
    provider.get_routes(CHICAGO, DENVER, DEPARTURE, LOAD_LB)

    ((url, params),) = session.calls
    assert url == (
        "https://api.tomtom.com/routing/1/calculateRoute/41.8781,-87.6298:39.7392,-104.9903/json"
    )
    assert params == [
        ("key", API_KEY),
        ("travelMode", "truck"),
        ("vehicleCommercial", "true"),
        ("vehicleWeight", "15876"),  # 35,000 lb x 0.45359237 = 15,875.7 kg
        ("departAt", "2026-12-08T14:00:00+00:00"),  # 08:00 at UTC-6, sent in UTC
        ("maxAlternatives", "2"),
        ("extendedRouteRepresentation", "travelTime"),
        ("extendedRouteRepresentation", "distance"),
    ]


@pytest.mark.parametrize(("pounds", "kilograms"), [(1, "0"), (2_205, "1000"), (80_000, "36287")])
def test_load_weight_is_converted_to_whole_kilograms(pounds: float, kilograms: str) -> None:
    provider, session = _routing(FakeResponse(200, _recording("tomtom_chi_mke_truck_alt2")))
    provider.get_routes(CHICAGO, MILWAUKEE, DEPARTURE, pounds)
    assert ("vehicleWeight", kilograms) in session.calls[0][1]


def test_via_point_request_routes_through_it_without_alternatives() -> None:
    provider, session = _routing(FakeResponse(200, _recording("tomtom_chi_mke_truck_alt2")))
    routes = provider.get_routes(CHICAGO, MILWAUKEE, DEPARTURE, LOAD_LB, via=ROCKFORD)

    url, params = session.calls[0]
    assert "/calculateRoute/41.8781,-87.6298:42.2711,-89.094:43.0389,-87.9065/json" in url
    assert ("maxAlternatives", "0") in params
    assert all(r.source is RouteSource.VIA_POINT_ALTERNATIVE for r in routes)


@pytest.mark.parametrize(
    ("departure", "load", "message"),
    [
        (datetime(2026, 12, 8, 8), LOAD_LB, "timezone-aware"),
        (DEPARTURE, 0, "positive"),
        (DEPARTURE, -5, "positive"),
        (DEPARTURE, float("nan"), "positive"),
        (DEPARTURE, float("inf"), "positive"),
    ],
)
def test_invalid_arguments_are_rejected_before_any_request(
    departure: datetime, load: float, message: str
) -> None:
    provider, session = _routing(FakeResponse(200, {}))
    with pytest.raises(ValueError, match=message):
        provider.get_routes(CHICAGO, DENVER, departure, load)
    assert session.calls == []


def test_client_needs_an_api_key() -> None:
    with pytest.raises(ValueError, match="API key"):
        TomTomClient(FakeSession(), "")  # type: ignore[arg-type]


# --- Routing: normalisation of recorded responses -----------------------------------------


@pytest.mark.parametrize(
    ("destination", "recording", "with_sections"),
    [
        (DENVER, "tomtom_chi_den_truck_alt2_progress", True),  # long trip, ~1,000 mi
        (MILWAUKEE, "tomtom_chi_mke_truck_alt2", False),  # short trip, ~90 mi
    ],
)
def test_recorded_routes_are_normalised_in_provider_order(
    destination: LatLon, recording: str, with_sections: bool
) -> None:
    raw = _recording(recording)
    provider, _ = _routing(FakeResponse(200, raw))
    routes = provider.get_routes(CHICAGO, destination, DEPARTURE, LOAD_LB)

    assert [r.route_id for r in routes] == ["route_1", "route_2", "route_3"]
    for route, raw_route in zip(routes, raw["routes"], strict=True):  # type: ignore[index]
        assert route.source is RouteSource.PROVIDER
        assert route.distance_miles == raw_route["summary"]["lengthInMeters"] / METERS_PER_MILE
        assert route.duration_seconds == raw_route["summary"]["travelTimeInSeconds"]
        first = raw_route["legs"][0]["points"][0]
        assert route.geometry.coordinates[0] == LatLon(first["latitude"], first["longitude"])
        assert bool(route.sections) is with_sections


# --- Routing: errors --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("recording", "message"),
    [
        ("tomtom_error_no_route_found", "No truck route was found between these places"),
        ("tomtom_error_map_matching_failure", "too far from a road the truck can use"),
    ],
)
def test_no_truck_route_is_reported_not_replaced_by_a_car_route(
    recording: str, message: str
) -> None:
    provider, session = _routing(FakeResponse(400, _recording(recording)))
    with pytest.raises(NoRouteError, match=message):
        provider.get_routes(CHICAGO, DENVER, DEPARTURE, LOAD_LB)
    assert len(session.calls) == 1  # no second request (no car fallback, no retry)
    assert all(("travelMode", "truck") in params for _, params in session.calls)


def test_empty_route_list_is_no_route() -> None:
    provider, _ = _routing(FakeResponse(200, {"formatVersion": "0.0.12", "routes": []}))
    with pytest.raises(NoRouteError):
        provider.get_routes(CHICAGO, DENVER, DEPARTURE, LOAD_LB)


@pytest.mark.parametrize(
    "body",
    [
        {"detailedError": {"code": "INVALID_PARAMETER", "message": "bad departAt"}},
        {"unexpected": True},
        None,
    ],
)
def test_other_rejections_stay_bad_responses(body: object) -> None:
    provider, _ = _routing(FakeResponse(400, body))
    with pytest.raises(BadResponseError, match=r"HTTP 400"):
        provider.get_routes(CHICAGO, DENVER, DEPARTURE, LOAD_LB)


@pytest.mark.parametrize("status", [401, 403])
def test_rejected_key_or_exhausted_quota_is_unavailable(status: int) -> None:
    provider, _ = _routing(FakeResponse(status, _recording("tomtom_error_unauthorized")))
    with pytest.raises(ProviderUnavailableError, match="quota exceeded or API key rejected"):
        provider.get_routes(CHICAGO, DENVER, DEPARTURE, LOAD_LB)


def test_rate_limit_is_retried_once_then_reported_as_quota() -> None:
    provider, session = _routing(FakeResponse(429))
    with pytest.raises(RateLimitedError, match="quota exceeded"):
        provider.get_routes(CHICAGO, DENVER, DEPARTURE, LOAD_LB)
    assert len(session.calls) == 2


# --- Secrets ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "outcome",
    [
        FakeResponse(401, _recording("tomtom_error_unauthorized")),
        FakeResponse(403),
        FakeResponse(429),
        FakeResponse(500),
        FakeResponse(400, {"detailedError": {"code": "INVALID_PARAMETER"}}),
        FakeResponse(200, "not an object"),
        requests.ConnectionError(f"HTTPSConnectionPool: /routing?key={API_KEY}"),
        requests.ReadTimeout(f"Read timed out: /routing?key={API_KEY}"),
    ],
    ids=["401", "403", "429", "500", "400", "bad-body", "connection", "timeout"],
)
def test_the_api_key_never_reaches_logs_or_errors(
    outcome: object, caplog: pytest.LogCaptureFixture
) -> None:
    provider, _ = _routing(outcome)
    with caplog.at_level(logging.DEBUG), pytest.raises(ProviderError) as caught:
        provider.get_routes(CHICAGO, DENVER, DEPARTURE, LOAD_LB)

    assert API_KEY not in caplog.text
    error: BaseException | None = caught.value
    while error is not None:  # the whole exception chain
        assert API_KEY not in str(error)
        error = error.__cause__ or error.__context__


# --- Geocoding ------------------------------------------------------------------------------


def test_recorded_geocoding_results_become_us_places() -> None:
    provider, _ = _geocoding(FakeResponse(200, _recording("tomtom_geocode_springfield")))
    places = provider.search("Springfield", 5)

    assert [(p.label, p.state_code) for p in places] == [
        ("Springfield, MO", "MO"),
        ("Springfield, IL", "IL"),
        ("Springfield, MA", "MA"),
        ("Springfield, VA", "VA"),
        ("Springfield, OR", "OR"),
    ]
    assert places[1].position == LatLon(39.79936, -89.643624)


def test_geocoding_request_is_us_only_and_encodes_the_query() -> None:
    provider, session = _geocoding(FakeResponse(200, _recording("tomtom_geocode_chicago")))
    provider.search("  St. Louis/../x?y#z  ", 5)

    url, params = session.calls[0]
    assert url == "https://api.tomtom.com/search/2/geocode/St.%20Louis%2F..%2Fx%3Fy%23z.json"
    assert params == [("key", API_KEY), ("countrySet", "US"), ("limit", "5")]
    assert ("typeahead", "true") not in params  # deprecated there: HTTP 400


@pytest.mark.parametrize("query", ["", "  ", "ab", " a  ", "\tz\n"])
def test_queries_under_three_characters_make_no_request(query: str) -> None:
    provider, session = _geocoding(FakeResponse(200, {"results": []}))
    assert provider.search(query, 5) == []
    assert session.calls == []


def test_non_us_and_incomplete_results_are_dropped() -> None:
    recording = _recording("tomtom_geocode_chicago")
    results = recording["results"]  # type: ignore[index]
    results[0]["address"]["countryCode"] = "CA"  # provider ignored countrySet
    results[1]["address"].pop("countrySubdivisionCode")
    results[2]["position"]["lat"] = "41.9"
    results[3]["position"]["lat"] = 123.0  # out of range
    provider, _ = _geocoding(FakeResponse(200, recording))

    assert [p.label for p in provider.search("Chicago", 5)] == ["North Chicago, IL"]


def test_never_more_results_than_the_limit() -> None:
    provider, _ = _geocoding(FakeResponse(200, _recording("tomtom_geocode_springfield")))
    assert len(provider.search("Springfield", 2)) == 2


def test_geocoding_limit_must_be_positive() -> None:
    provider, _ = _geocoding(FakeResponse(200, {"results": []}))
    with pytest.raises(ValueError, match="limit"):
        provider.search("Chicago", 0)


@pytest.mark.parametrize("body", [[], {"summary": {}}, {"results": "none"}])
def test_malformed_geocoding_response_raises(body: object) -> None:
    provider, _ = _geocoding(FakeResponse(200, body))
    with pytest.raises(BadResponseError, match="no results list"):
        provider.search("Chicago", 5)


def test_geocoding_quota_error_is_unavailable() -> None:
    provider, _ = _geocoding(FakeResponse(403))
    with pytest.raises(ProviderUnavailableError, match=QUOTA_MESSAGE.split(";")[0]):
        provider.search("Chicago", 5)


def test_what_the_user_typed_stays_out_of_the_logs(caplog: pytest.LogCaptureFixture) -> None:
    provider, _ = _geocoding(FakeResponse(200, _recording("tomtom_geocode_chicago")))
    with caplog.at_level(logging.DEBUG):
        provider.search("1600 Private Lane, Chicago", 5)

    assert "TomTom GET /search/2/geocode -> 200" in caplog.text
    assert "Private" not in caplog.text and API_KEY not in caplog.text
