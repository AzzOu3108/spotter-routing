"""Tests for the browser-fetched weather flow (DEV-35).

``POST /api/trips/weather-plan/`` lists the Open-Meteo requests; the browser makes
them and sends the answers to ``POST /api/trips/analyze/`` as ``weather_forecasts``.

Everything below the views is real: the dev fixture's routes behind the routing
cache, the supplied-weather provider, and the server's Open-Meteo adapter, whose HTTP
session is a fake that records every request.
"""

import json
import threading
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import jsonschema
import pytest
from django.core.cache import caches
from rest_framework.test import APIClient

from trips.domain.models import LatLon, Route
from trips.providers.errors import ProviderUnavailableError
from trips.providers.routing.fixture import FixtureRoutingProvider
from trips.providers.weather.open_meteo import FORECAST_URL, HOURLY_VARIABLES

PLAN_URL = "/api/trips/weather-plan/"
ANALYZE_URL = "/api/trips/analyze/"
SCHEMA = json.loads(
    (Path(__file__).parents[1] / "api" / "schema" / "analyze_response.schema.json").read_text(
        encoding="utf-8"
    )
)
CHICAGO = {"label": "Chicago, IL", "lat": 41.8781, "lon": -87.6298}
DENVER = {"label": "Denver, CO", "lat": 39.7392, "lon": -104.9903}
_STAMP = "%Y-%m-%dT%H:%M"


def _body(**changes: Any) -> dict[str, Any]:
    now = datetime.now(ZoneInfo("America/Chicago")).replace(minute=0, second=0, microsecond=0)
    body: dict[str, Any] = {
        "origin": dict(CHICAGO),
        "destination": dict(DENVER),
        "departure_time": (now + timedelta(hours=2)).isoformat(),
        "load_weight_lb": 35000,
        "checkpoint_interval_miles": 25,
    }
    body.update(changes)
    return body


def _location(params: Mapping[str, str], wind: float) -> dict[str, Any]:
    """One location of a valid Open-Meteo answer to ``params``, with this wind speed."""
    start = datetime.strptime(params["start_hour"], _STAMP).replace(tzinfo=UTC)
    end = datetime.strptime(params["end_hour"], _STAMP).replace(tzinfo=UTC)
    hours = int((end - start) / timedelta(hours=1)) + 1
    values = {name: [0.0] * hours for name in HOURLY_VARIABLES}
    values["wind_speed_10m"] = [wind] * hours
    return {
        "latitude": 0.0,  # Open-Meteo's own fields the browser does not need to send
        "elevation": 180.0,
        "utc_offset_seconds": 0,
        "hourly_units": {
            "time": "iso8601",
            "wind_speed_10m": "mp/h",
            "rain": "inch",
            "showers": "inch",
            "snowfall": "inch",
            "wind_gusts_10m": "mp/h",
        },
        "hourly": {
            "time": [(start + timedelta(hours=i)).strftime(_STAMP) for i in range(hours)],
            **values,
        },
    }


class FakeResponse:
    def __init__(self, body: object) -> None:
        self.status_code = 200
        self.headers: dict[str, str] = {}
        self._body = body

    def json(self) -> object:
        return self._body


class FakeOpenMeteoSession:
    """The server's HTTP session: answers with wind 5 mph and records every request."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.calls: list[dict[str, str]] = []

    def get(self, url: str, params: Mapping[str, str], timeout: float) -> FakeResponse:
        with self._lock:
            self.calls.append(dict(params))
        count = len(params["latitude"].split(","))
        body = [_location(params, 5.0) for _ in range(count)]
        return FakeResponse(body if count > 1 else body[0])

    @property
    def cells_fetched(self) -> int:
        return sum(len(call["latitude"].split(",")) for call in self.calls)


@pytest.fixture(autouse=True)
def fixture_routing(settings: Any) -> Iterator[None]:
    settings.ROUTING_PROVIDER = "fixture"
    settings.DEBUG = True
    settings.WEATHER_LOCATION_BUDGET = 250
    caches["default"].clear()
    yield
    caches["default"].clear()


@pytest.fixture
def server_weather(monkeypatch: pytest.MonkeyPatch) -> FakeOpenMeteoSession:
    session = FakeOpenMeteoSession()
    monkeypatch.setattr("trips.providers.factory.shared_session", lambda: session)
    return session


@pytest.fixture
def client() -> APIClient:
    return APIClient()


def _plan(client: APIClient, body: dict[str, Any] | None = None) -> dict[str, Any]:
    response = client.post(PLAN_URL, body or _body(), format="json")
    assert response.status_code == 200, response.content
    data: dict[str, Any] = response.json()
    return data


def _browser_fetch(
    plan: Mapping[str, Any], wind: float = 30.0, keep: int | None = None
) -> list[dict[str, Any]]:
    """What the browser sends back: one answer per planned cell (the first ``keep``)."""
    forecasts = [
        {"lat": cell["lat"], "lon": cell["lon"], "forecast": _location(request["params"], wind)}
        for request in plan["requests"]
        for cell in request["cells"]
    ]
    return forecasts[:keep]


def _analyze(client: APIClient, body: dict[str, Any]) -> dict[str, Any]:
    response = client.post(ANALYZE_URL, body, format="json")
    assert response.status_code == 200, response.content
    data: dict[str, Any] = response.json()
    jsonschema.validate(data, SCHEMA)
    return data


def _checkpoints(data: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [c for route in data["routes"] for c in route["checkpoints"]]


def _codes(data: Mapping[str, Any]) -> list[str]:
    return [w["code"] for w in data["warnings"]]


# --- The plan --------------------------------------------------------------------------------


def test_the_plan_lists_open_meteo_requests_for_every_cell_once(client: APIClient) -> None:
    plan = _plan(client)

    assert plan["url"] == FORECAST_URL == "https://api.open-meteo.com/v1/forecast"
    cells = [(c["lat"], c["lon"]) for r in plan["requests"] for c in r["cells"]]
    assert 0 < len(cells) <= 250
    assert len(set(cells)) == len(cells)
    for request in plan["requests"]:
        params = request["params"]
        assert params["latitude"] == ",".join(str(c["lat"]) for c in request["cells"])
        assert params["longitude"] == ",".join(str(c["lon"]) for c in request["cells"])
        assert params["hourly"] == ",".join(HOURLY_VARIABLES)
        assert (params["timezone"], params["wind_speed_unit"]) == ("GMT", "mph")
        assert params["precipitation_unit"] == "inch"


def test_the_plan_names_the_cells_the_analysis_uses(
    client: APIClient, monkeypatch: pytest.MonkeyPatch, server_weather: FakeOpenMeteoSession
) -> None:
    plan = _plan(client)

    _analyze(client, _body())

    planned = [request["params"] for request in plan["requests"]]
    assert server_weather.calls == planned


def test_the_plan_covers_the_whole_trip_and_the_48_hour_corridor(client: APIClient) -> None:
    body = _body()
    departure = datetime.fromisoformat(body["departure_time"])

    (request, *_) = _plan(client, body)["requests"]

    start = datetime.strptime(request["params"]["start_hour"], _STAMP).replace(tzinfo=UTC)
    end = datetime.strptime(request["params"]["end_hour"], _STAMP).replace(tzinfo=UTC)
    assert start == departure
    assert end >= departure + timedelta(hours=48)


def test_the_plan_and_the_analysis_ask_the_routing_provider_once(
    client: APIClient, monkeypatch: pytest.MonkeyPatch, server_weather: FakeOpenMeteoSession
) -> None:
    calls: list[LatLon | None] = []
    real = FixtureRoutingProvider.get_routes

    def counting(self: FixtureRoutingProvider, *args: Any, **kwargs: Any) -> list[Route]:
        calls.append(kwargs.get("via"))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(FixtureRoutingProvider, "get_routes", counting)
    body = _body()

    plan = _plan(client, body)
    after_plan = len(calls)
    _analyze(client, {**body, "weather_forecasts": _browser_fetch(plan)})

    assert after_plan >= 1
    assert len(calls) == after_plan


def test_the_plan_refuses_what_the_analysis_refuses(client: APIClient) -> None:
    response = client.post(PLAN_URL, _body(load_weight_lb=0), format="json")

    assert response.status_code == 400
    assert response.json()["error"]["fields"]["load_weight_lb"] == [
        "Load weight must be more than 0 lb"
    ]


def test_the_plan_reports_a_routing_outage_like_the_analysis(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    class DownRouting:
        def get_routes(self, *args: Any, **kwargs: Any) -> list[Route]:
            raise ProviderUnavailableError("routing is down")

    monkeypatch.setattr("trips.api.views.get_routing_provider", DownRouting)

    response = client.post(PLAN_URL, _body(), format="json")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "provider_unavailable"


def test_the_plan_only_accepts_post(client: APIClient) -> None:
    assert client.get(PLAN_URL).status_code == 405


# --- The analysis with the browser's forecasts -----------------------------------------------


def test_with_every_forecast_supplied_the_server_fetches_no_weather(
    client: APIClient, server_weather: FakeOpenMeteoSession
) -> None:
    plan = _plan(client)
    body = {**_body(), "weather_forecasts": _browser_fetch(plan, wind=30.0)}

    data = _analyze(client, body)

    assert server_weather.calls == []
    checkpoints = _checkpoints(data)
    assert checkpoints
    assert all(c["weather"]["wind_mph"] == 30.0 for c in checkpoints)
    assert "weather_unavailable" not in _codes(data)
    assert "missing_forecast" not in _codes(data)
    assert all(r["summary"]["forecast_coverage_pct"] == 100.0 for r in data["routes"])


def test_the_body_with_every_forecast_fits_the_upload_limit(client: APIClient) -> None:
    from django.conf import settings

    plan = _plan(client)
    body = {**_body(), "weather_forecasts": _browser_fetch(plan)}

    assert len(json.dumps(body)) < settings.DATA_UPLOAD_MAX_MEMORY_SIZE


def test_the_server_fetches_only_the_cells_the_browser_could_not(
    client: APIClient, server_weather: FakeOpenMeteoSession
) -> None:
    plan = _plan(client)
    total = sum(len(r["cells"]) for r in plan["requests"])
    supplied = _browser_fetch(plan, wind=30.0, keep=total // 2)

    data = _analyze(client, {**_body(), "weather_forecasts": supplied})

    assert server_weather.cells_fetched == total - total // 2
    winds = {c["weather"]["wind_mph"] for c in _checkpoints(data)}
    assert winds <= {30.0, 5.0}
    assert "missing_forecast" not in _codes(data)


def test_an_empty_list_means_the_server_fetches_everything(
    client: APIClient, server_weather: FakeOpenMeteoSession
) -> None:
    plan = _plan(client)

    data = _analyze(client, {**_body(), "weather_forecasts": []})

    assert server_weather.cells_fetched == sum(len(r["cells"]) for r in plan["requests"])
    assert {c["weather"]["wind_mph"] for c in _checkpoints(data)} == {5.0}


def test_a_forecast_for_a_cell_not_in_the_plan_is_ignored(
    client: APIClient, server_weather: FakeOpenMeteoSession
) -> None:
    plan = _plan(client)
    stray = {**_browser_fetch(plan)[0], "lat": 25.0, "lon": -80.0}

    data = _analyze(client, {**_body(), "weather_forecasts": [stray]})

    assert {c["weather"]["wind_mph"] for c in _checkpoints(data)} == {5.0}


def test_a_forecast_that_fails_the_checks_is_fetched_by_the_server(
    client: APIClient, server_weather: FakeOpenMeteoSession
) -> None:
    plan = _plan(client)
    supplied = _browser_fetch(plan, wind=30.0)
    supplied[0]["forecast"]["hourly_units"]["wind_speed_10m"] = "km/h"

    _analyze(client, {**_body(), "weather_forecasts": supplied})

    assert server_weather.cells_fetched == 1


def _error(client: APIClient, body: object) -> tuple[int, dict[str, Any]]:
    response = client.post(ANALYZE_URL, body, format="json")
    return response.status_code, response.json()["error"]


def test_more_forecasts_than_the_weather_budget_are_refused(
    client: APIClient, settings: Any
) -> None:
    settings.WEATHER_LOCATION_BUDGET = 2
    item = {"lat": 41.9, "lon": -87.6, "forecast": {}}

    status, error = _error(client, {**_body(), "weather_forecasts": [item] * 3})

    assert status == 400
    assert error["fields"]["weather_forecasts"] == ["Send at most 2 weather forecasts"]


@pytest.mark.parametrize(
    ("forecasts", "field"),
    [
        ("not a list", "weather_forecasts"),
        ([{"lat": "41.9", "lon": -87.6, "forecast": {}}], "weather_forecasts.0.lat"),
        ([{"lat": 41.9, "lon": -200, "forecast": {}}], "weather_forecasts.0.lon"),
        ([{"lat": 41.9, "lon": -87.6, "forecast": "sunny"}], "weather_forecasts.0.forecast"),
        ([{"lat": 41.9, "lon": -87.6}], "weather_forecasts.0.forecast"),
        ([{"lat": 41.9, "lon": -87.6, "forecast": {}}, 7], "weather_forecasts.1"),
    ],
    ids=["not a list", "text lat", "lon out of range", "text forecast", "no forecast", "number"],
)
def test_malformed_forecasts_are_refused_with_the_field_named(
    client: APIClient, forecasts: object, field: str
) -> None:
    status, error = _error(client, {**_body(), "weather_forecasts": forecasts})

    assert status == 400
    assert field in error["fields"]
    assert error["message"] == error["fields"][field][0]


def test_a_body_over_the_upload_limit_is_refused(client: APIClient, settings: Any) -> None:
    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = 2000
    item = {"lat": 41.9, "lon": -87.6, "forecast": {"padding": "x" * 3000}}

    status, error = _error(client, {**_body(), "weather_forecasts": [item]})

    assert status == 413
    assert error == {"code": "request_too_large", "message": "The request is too large"}


def test_a_body_just_under_the_limit_is_read(client: APIClient, settings: Any) -> None:
    body = json.dumps(_body())
    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = len(body)

    response = client.post(PLAN_URL, body, content_type="application/json")

    assert response.status_code == 200
