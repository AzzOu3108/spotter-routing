"""Tests for POST /api/trips/analyze/ and the analyze-trip use case (DEV-20).

Routes come from the dev fixture (recorded TomTom truck routes, Chicago -> Denver).
Weather comes from fakes, so the tests never call a live API and every forecast
value is known. Every 200 response is checked against the shared JSON Schema.
"""

import gzip
import json
import math
import threading
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import jsonschema
import pytest
from django.core.cache import caches
from rest_framework.test import APIClient

from trips.domain.geo import build_route_geometry, haversine_miles
from trips.domain.models import HourlyForecast, LatLon, Route, RouteSource
from trips.domain.ranking import rank_routes
from trips.providers.errors import (
    BadResponseError,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
)
from trips.providers.routing.base import DEV_FIXTURE_WARNING
from trips.providers.routing.fixture import FIXTURE_DIR, FixtureRoutingProvider
from trips.providers.routing.tomtom_parser import parse_routes
from trips.providers.weather.open_meteo import HOURLY_VARIABLES, OpenMeteoWeatherProvider

URL = "/api/trips/analyze/"
SCHEMA = json.loads(
    (Path(__file__).parents[1] / "api" / "schema" / "analyze_response.schema.json").read_text(
        encoding="utf-8"
    )
)
CHICAGO_TZ = ZoneInfo("America/Chicago")
CHICAGO = {"label": "Chicago, IL", "lat": 41.8781, "lon": -87.6298}
DENVER = {"label": "Denver, CO", "lat": 39.7392, "lon": -104.9903}
_STAMP = "%Y-%m-%dT%H:%M"

# (wind mph, rain in, showers in, snowfall in, gusts mph) at one cell and hour.
Weather = tuple[float | None, float | None, float | None, float | None, float | None]
CALM: Weather = (10.0, 0.0, 0.0, 0.0, 15.0)


def _departure(hours_ahead: int = 2) -> datetime:
    now = datetime.now(CHICAGO_TZ).replace(minute=0, second=0, microsecond=0)
    return now + timedelta(hours=hours_ahead)


def _body(**changes: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "origin": dict(CHICAGO),
        "destination": dict(DENVER),
        "departure_time": _departure().isoformat(),
        "load_weight_lb": 35000,
        "checkpoint_interval_miles": 25,
    }
    body.update(changes)
    return body


class FakeWeather:
    """A WeatherProvider whose values come from ``weather_at(cell, hour)``; records calls."""

    def __init__(
        self,
        weather_at: Callable[[LatLon, datetime], Weather] = lambda cell, hour: CALM,
        *,
        error: ProviderError | None = None,
        missing: Callable[[LatLon], bool] = lambda cell: False,
        max_hours: int | None = None,
    ) -> None:
        self.weather_at = weather_at
        self.error = error
        self.missing = missing
        self.max_hours = max_hours
        self.calls: list[tuple[tuple[LatLon, ...], datetime, datetime]] = []

    def get_hourly(
        self, cells: Sequence[LatLon], start_utc: datetime, end_utc: datetime
    ) -> dict[LatLon, HourlyForecast | None]:
        self.calls.append((tuple(cells), start_utc, end_utc))
        if self.error is not None:
            raise self.error
        count = int((end_utc - start_utc) / timedelta(hours=1)) + 1
        if self.max_hours is not None:
            count = min(count, self.max_hours)  # like a provider's forecast horizon
        result: dict[LatLon, HourlyForecast | None] = {}
        for cell in cells:
            if self.missing(cell):
                result[cell] = None
                continue
            hours = [self.weather_at(cell, start_utc + timedelta(hours=h)) for h in range(count)]
            wind, rain, showers, snow, gusts = (
                tuple(series) for series in zip(*hours, strict=True)
            )
            result[cell] = HourlyForecast(start_utc, wind, rain, showers, snow, gusts)
        return result


class StubRouting:
    """A RoutingProvider returning the fixture's routes, changed by ``edit``, or raising."""

    def __init__(
        self,
        edit: Callable[[list[Route]], list[Route]] = lambda routes: routes,
        error: ProviderError | None = None,
    ) -> None:
        self.edit = edit
        self.error = error

    def get_routes(
        self,
        origin: LatLon,
        destination: LatLon,
        departure_utc: datetime,
        load_weight_lb: float,
        via: LatLon | None = None,
    ) -> list[Route]:
        if self.error is not None:
            raise self.error
        routes = FixtureRoutingProvider().get_routes(
            origin, destination, departure_utc, load_weight_lb, via
        )
        return self.edit(routes)


@pytest.fixture(autouse=True)
def fixture_routing(settings: Any) -> Iterator[None]:
    settings.ROUTING_PROVIDER = "fixture"
    settings.DEBUG = True
    settings.WEATHER_LOCATION_BUDGET = 250
    caches["default"].clear()
    yield
    caches["default"].clear()


@pytest.fixture
def client() -> APIClient:
    return APIClient()


def _use_weather(monkeypatch: pytest.MonkeyPatch, weather: object) -> None:
    monkeypatch.setattr("trips.api.views.get_weather_provider", lambda supplied=None: weather)


def _use_routing(monkeypatch: pytest.MonkeyPatch, routing: object) -> None:
    monkeypatch.setattr("trips.api.views.get_routing_provider", lambda: routing)


def _post(client: APIClient, body: object) -> Any:
    return client.post(URL, body, format="json")


def _analyze(
    client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
    weather: FakeWeather | None = None,
    **changes: Any,
) -> dict[str, Any]:
    """POST a valid request, assert 200 and the shared schema, return the JSON."""
    _use_weather(monkeypatch, weather or FakeWeather())
    response = _post(client, _body(**changes))
    assert response.status_code == 200, response.content
    data: dict[str, Any] = response.json()
    jsonschema.validate(data, SCHEMA)
    return data


def _codes(data: Mapping[str, Any]) -> list[str]:
    return [w["code"] for w in data["warnings"]]


def _warning(data: Mapping[str, Any], code: str) -> dict[str, str]:
    (warning,) = [w for w in data["warnings"] if w["code"] == code]
    return dict(warning)


# --- Success ----------------------------------------------------------------------------------


def test_three_routes_are_analysed_ranked_and_match_the_shared_schema(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _analyze(client, monkeypatch)

    routes = data["routes"]
    assert [r["route_id"] for r in routes] == ["route_1", "route_2", "route_3"]
    assert sorted(r["rank"] for r in routes) == [1, 2, 3]
    (best,) = [r for r in routes if r["recommended"]]
    assert best["rank"] == 1
    assert data["recommendation"]["route_id"] == best["route_id"]
    assert data["recommendation"]["label"] == best["label"]
    assert {r["source"] for r in routes} == {"dev_fixture"}
    assert data["trip"]["origin_timezone"] == "America/Chicago"
    assert data["trip"]["origin"] == CHICAGO
    assert "fewer_routes" not in _codes(data)
    assert _warning(data, "dev_fixture") == {
        "code": "dev_fixture",
        "severity": "warning",
        "message": DEV_FIXTURE_WARNING,
    }


def test_route_details_follow_the_full_provider_route(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _analyze(client, monkeypatch)
    provider = FixtureRoutingProvider().get_routes(
        LatLon(CHICAGO["lat"], CHICAGO["lon"]),
        LatLon(DENVER["lat"], DENVER["lon"]),
        datetime.now(UTC),
        35000,
    )

    for route, raw in zip(data["routes"], provider, strict=True):
        line = route["geometry"]["coordinates"]
        full = raw.geometry.coordinates
        assert len(full) > 1500 >= len(line)  # simplified for display only
        assert line[0] == [round(full[0].lon, 6), round(full[0].lat, 6)]
        assert line[-1] == [round(full[-1].lon, 6), round(full[-1].lat, 6)]
        assert route["distance_miles"] == raw.distance_miles  # not re-measured
        assert route["duration_seconds"] == raw.duration_seconds
        assert route["eta_method"] == "provider_sections"
        assert route["summary"]["exceeds_11h_driving"] is True

        checkpoints = route["checkpoints"]
        assert checkpoints[0]["distance_from_start_miles"] == 0
        assert checkpoints[1]["distance_from_start_miles"] == 25
        assert checkpoints[-1]["is_endpoint"] and checkpoints[0]["is_endpoint"]
        assert sum(c["segment_miles"] for c in checkpoints) == pytest.approx(raw.distance_miles)
        assert checkpoints[-1]["eta"] == route["arrival_time"]
        assert checkpoints[0]["eta"] == data["trip"]["departure_time"]

        positions = route["positions_by_hour"]
        assert positions[0]["distance_from_start_miles"] == 0
        assert positions[0]["arrived"] is False
        assert positions[-1]["arrived"] is True  # every route takes under 48 h
        distances = [p["distance_from_start_miles"] for p in positions]
        assert distances == sorted(distances)


def test_checkpoint_weather_is_read_at_the_eta_and_rain_includes_showers(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 0.01 + 0.09 is 0.1 exactly: Moderate rain (in float it is 0.0999..., which is Low).
    weather = FakeWeather(lambda cell, hour: (20.0, 0.01, 0.09, 0.0, 31.0))
    data = _analyze(client, monkeypatch, weather)

    checkpoint = data["routes"][0]["checkpoints"][3]
    assert checkpoint["weather"] == {
        "wind_mph": 20.0,
        "wind_gusts_mph": 31.0,
        "rain_in_hr": 0.1,
        "snow_in_hr": 0.0,
    }
    assert checkpoint["risk"] == {
        "wind": "Low",
        "rain": "Moderate",
        "snow": "Low",
        "overall": "Moderate",
    }


def test_eta_selects_the_forecast_hour_for_each_checkpoint(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    departure = _departure()
    # Wind equals the hours since departure, so each checkpoint shows which hour it read.
    weather = FakeWeather(
        lambda cell, hour: ((hour - departure).total_seconds() / 3600, 0.0, 0.0, 0.0, None)
    )
    data = _analyze(client, monkeypatch, weather, departure_time=departure.isoformat())

    for checkpoint in data["routes"][0]["checkpoints"]:
        eta = datetime.fromisoformat(checkpoint["eta"])
        hours = (eta - departure).total_seconds() / 3600
        # Wind is instantaneous: the nearest hour (half past rounds up).
        assert checkpoint["weather"]["wind_mph"] == int(hours + 0.5)
        # The response names the hours it read: wind the nearest, totals the closing one.
        wind_hour = departure + timedelta(hours=int(hours + 0.5))
        totals_hour = departure + timedelta(hours=math.ceil(hours))
        assert checkpoint["forecast_hours"] == {
            "wind": wind_hour.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "totals": totals_hour.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }


def test_ranking_and_reason_come_from_the_domain(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = []

    def spy(candidates: Any) -> Any:
        ranking = rank_routes(candidates)
        seen.append(ranking)
        return ranking

    monkeypatch.setattr("trips.services.analyze_trip.rank_routes", spy)
    data = _analyze(client, monkeypatch)

    (ranking,) = seen
    assert data["recommendation"] == {
        "route_id": ranking.recommended.route_id,
        "label": ranking.recommended.label,
        "reason": ranking.reason,
    }
    assert [r["route_id"] for r in sorted(data["routes"], key=lambda r: r["rank"])] == [
        c.route_id for c in ranking.ordered
    ]


def test_high_wind_on_the_fastest_route_moves_the_recommendation(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 40 mph (High) along I-80 in Iowa and Nebraska, which only route 1 uses.
    def weather_at(cell: LatLon, hour: datetime) -> Weather:
        on_i80 = 40.3 < cell.lat < 42.0 and -102.0 < cell.lon < -90.0
        return (40.0 if on_i80 else 10.0, 0.0, 0.0, 0.0, None)

    data = _analyze(client, monkeypatch, FakeWeather(weather_at))

    by_id = {r["route_id"]: r for r in data["routes"]}
    assert by_id["route_1"]["summary"]["high_miles"] > 0
    assert by_id["route_2"]["summary"]["high_miles"] == 0
    assert by_id["route_1"]["rank"] == 3
    assert data["recommendation"]["route_id"] == "route_2"
    assert data["recommendation"]["reason"].startswith("Equal risk; Route 2 is")


# --- Partial results (200 with warnings) -------------------------------------------------------


def test_fewer_than_three_routes_is_a_result_with_a_warning(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_routing(monkeypatch, StubRouting(lambda routes: routes[:1]))
    data = _analyze(client, monkeypatch)

    assert [r["route_id"] for r in data["routes"]] == ["route_1"]
    assert data["recommendation"]["reason"] == "Only one route available"
    warning = _warning(data, "fewer_routes")
    assert warning["severity"] == "warning"
    # The dev fixture has no via-point routes, so the search finds nothing more.
    assert warning["message"] == (
        "Only 1 route option available; no other distinct truck route was found"
    )


class ViaReplayRouting:
    """The fixture's fastest route only, and the recorded TomTom via-point routes."""

    def __init__(self) -> None:
        self.via_calls = 0

    def get_routes(
        self,
        origin: LatLon,
        destination: LatLon,
        departure_utc: datetime,
        load_weight_lb: float,
        via: LatLon | None = None,
    ) -> list[Route]:
        if via is None:
            return FixtureRoutingProvider().get_routes(
                origin, destination, departure_utc, load_weight_lb
            )[:1]
        self.via_calls += 1
        side = "left" if via.lat < 40.9 else "right"  # south or north of the midpoint
        name = f"tomtom_chi_den_via_{side}_150.json.gz"
        with gzip.open(FIXTURE_DIR / name, "rt", encoding="utf-8") as recording:
            return parse_routes(json.load(recording), RouteSource.VIA_POINT_ALTERNATIVE)


def test_via_point_routes_complete_the_three_options(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    routing = ViaReplayRouting()
    _use_routing(monkeypatch, routing)
    data = _analyze(client, monkeypatch)

    assert [(r["route_id"], r["source"]) for r in data["routes"]] == [
        ("route_1", "dev_fixture"),
        ("route_2", "via_point_alternative"),
        ("route_3", "via_point_alternative"),
    ]
    assert routing.via_calls == 2
    assert "fewer_routes" not in _codes(data)
    assert [len(r["checkpoints"]) for r in data["routes"]] == [42, 49, 53]


def test_a_short_trip_skips_the_alternative_search_and_says_so(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    start = LatLon(CHICAGO["lat"], CHICAGO["lon"])
    end = LatLon(41.98, -87.6298)  # about 7 miles north
    miles = haversine_miles(start, end)
    short = Route(
        "route_1", build_route_geometry([start, end], miles), miles, 900, RouteSource.PROVIDER
    )

    class OneShortRoute:
        def get_routes(self, *args: object, **kwargs: object) -> list[Route]:
            return [short]

    _use_routing(monkeypatch, OneShortRoute())
    data = _analyze(
        client, monkeypatch, destination={"label": "Evanston", "lat": 41.98, "lon": -87.6298}
    )

    assert len(data["routes"]) == 1
    assert _warning(data, "fewer_routes")["message"] == (
        "Only 1 route option available; the trip is too short to search for alternative routes"
    )


def test_weather_outage_returns_routes_with_every_risk_unknown(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _analyze(
        client, monkeypatch, FakeWeather(error=ProviderUnavailableError("Open-Meteo is down"))
    )

    assert len(data["routes"]) == 3
    for route in data["routes"]:
        summary = route["summary"]
        assert summary["incomplete"] is True
        assert summary["unknown_miles"] == summary["total_miles"]
        assert summary["low_miles"] == 0  # missing weather is never Low
        assert summary["average_risk_score"] is None
        assert summary["forecast_coverage_pct"] == 0
        for checkpoint in route["checkpoints"]:
            assert set(checkpoint["weather"].values()) == {None}  # nothing made up
            assert set(checkpoint["risk"].values()) == {"Unknown"}
    assert {s for row in data["corridor"]["risk_score"] for s in row} == {None}
    assert _warning(data, "weather_unavailable")["severity"] == "warning"
    assert "missing_forecast" not in _codes(data)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (RateLimitedError("Open-Meteo rate limit reached"), "usage limit has been reached"),
        (ProviderTimeoutError("Open-Meteo did not answer in time"), "did not answer in time"),
        (ProviderUnavailableError("Open-Meteo could not be reached"), "could not be reached"),
        (BadResponseError("Open-Meteo rejected the request (HTTP 400)"), "could not be used"),
    ],
)
def test_the_weather_warning_names_the_kind_of_failure(
    client: APIClient, monkeypatch: pytest.MonkeyPatch, error: ProviderError, reason: str
) -> None:
    # The only clue on a host whose logs are hard to reach (DEV-35).
    data = _analyze(client, monkeypatch, FakeWeather(error=error))

    message = _warning(data, "weather_unavailable")["message"]
    assert message.startswith("Weather forecasts are unavailable right now (the weather service")
    assert reason in message
    assert "Open-Meteo" not in message  # our words, never the provider's error text


def test_at_most_three_routes_are_analysed(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_routing(monkeypatch, StubRouting(lambda r: [*r, replace(r[0], route_id="route_4")]))
    data = _analyze(client, monkeypatch)

    assert [r["route_id"] for r in data["routes"]] == ["route_1", "route_2", "route_3"]


def test_weather_is_fetched_until_the_arrival_of_a_trip_longer_than_48_hours(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def slow_first_route(routes: list[Route]) -> list[Route]:
        return [replace(routes[0], duration_seconds=60 * 3600, sections=()), *routes[1:]]

    _use_routing(monkeypatch, StubRouting(slow_first_route))
    weather = FakeWeather()
    departure = _departure()
    data = _analyze(client, monkeypatch, weather, departure_time=departure.isoformat())

    (call,) = weather.calls
    assert call[2] == (departure + timedelta(hours=60)).astimezone(UTC)
    route = data["routes"][0]
    assert route["eta_method"] == "distance_weighted"
    assert route["checkpoints"][-1]["risk"]["overall"] == "Low"  # forecast reaches arrival
    assert route["positions_by_hour"][-1]["arrived"] is False  # still driving at +48 h


def test_cells_without_a_forecast_are_unknown_and_reported(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    weather = FakeWeather(missing=lambda cell: cell.lon < -100.0)  # no data in the west
    data = _analyze(client, monkeypatch, weather)

    route = data["routes"][0]
    unknown = [c for c in route["checkpoints"] if c["risk"]["overall"] == "Unknown"]
    assert unknown and all(c["longitude"] < -99.9 for c in unknown)
    assert route["summary"]["unknown_miles"] > 0
    assert route["summary"]["incomplete"] is True  # more than 10% of the route
    warning = _warning(data, "missing_forecast")
    assert "never as Low" in warning["message"]


def test_trip_beyond_the_forecast_horizon_has_unknown_checkpoints(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The provider has only 6 hours of forecast left, as near its 16-day horizon.
    data = _analyze(client, monkeypatch, FakeWeather(max_hours=6))

    for route in data["routes"]:
        risks = [c["risk"]["overall"] for c in route["checkpoints"]]
        assert risks[0] == "Low"
        assert risks[-1] == "Unknown"
        assert route["summary"]["incomplete"] is True
    assert "missing_forecast" in _codes(data)
    hour_7 = [row[7] for row in data["corridor"]["risk_score"]]
    assert set(hour_7) == {None}


def test_every_route_with_no_travel_still_ranks_with_a_danger_warning(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _analyze(
        client, monkeypatch, FakeWeather(lambda cell, hour: (60.0, 0.0, 0.0, 0.0, None))
    )

    assert all(r["summary"]["has_no_travel"] for r in data["routes"])
    assert data["recommendation"]["route_id"] == "route_1"  # fewest No Travel miles
    warning = _warning(data, "all_routes_no_travel")
    assert warning["severity"] == "danger"
    assert "no route is safe" in warning["message"]


def test_some_routes_with_no_travel_get_no_danger_warning(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def weather_at(cell: LatLon, hour: datetime) -> Weather:
        return (60.0 if cell.lat > 43.0 else 10.0, 0.0, 0.0, 0.0, None)  # I-90 only

    data = _analyze(client, monkeypatch, FakeWeather(weather_at))

    assert [r["summary"]["has_no_travel"] for r in data["routes"]] == [False, False, True]
    assert "all_routes_no_travel" not in _codes(data)


def test_a_short_trip_has_no_driving_limit_notice(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    milwaukee = {"label": "Milwaukee, WI", "lat": 43.0389, "lon": -87.9065}
    data = _analyze(client, monkeypatch, destination=milwaukee)

    assert not any(r["summary"]["exceeds_11h_driving"] for r in data["routes"])
    assert "driving_limit" not in _codes(data)


def test_routes_over_11_hours_get_a_driving_limit_notice(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    warning = _warning(_analyze(client, monkeypatch), "driving_limit")
    assert warning["severity"] == "info"
    assert warning["message"].startswith("Route 1, Route 2, Route 3 need more than 11 hours")


def test_one_long_route_gets_a_singular_driving_limit_notice(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def only_the_first_is_long(routes: list[Route]) -> list[Route]:
        return [routes[0]] + [
            replace(r, duration_seconds=10 * 3600.0, sections=()) for r in routes[1:]
        ]

    _use_routing(monkeypatch, StubRouting(only_the_first_is_long))
    warning = _warning(_analyze(client, monkeypatch), "driving_limit")
    assert warning["message"].startswith("Route 1 needs more than 11 hours of driving.")


# --- Rest breaks (DEV-28) ----------------------------------------------------------------------

HOUR = timedelta(hours=1)


def _offset_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def test_without_the_flag_there_are_no_rest_stops(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _analyze(client, monkeypatch)

    assert data["trip"]["include_rest_breaks"] is False
    departure = _departure()
    for route in data["routes"]:
        assert route["rest_stops"] == []
        driving = timedelta(seconds=round(route["duration_seconds"]))
        assert _offset_time(route["arrival_time"]) == departure + driving


def test_rest_breaks_add_stops_to_the_arrival_and_later_checkpoints(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain = _analyze(client, monkeypatch)
    data = _analyze(client, monkeypatch, include_rest_breaks=True)

    assert data["trip"]["include_rest_breaks"] is True
    departure = _departure()
    # route_1 drives 14.1 h: a break after 8 h, a rest after 11 h.
    route, plain_route = data["routes"][0], plain["routes"][0]
    stops = route["rest_stops"]
    assert [s["kind"] for s in stops] == ["break", "rest"]
    assert [s["duration_seconds"] for s in stops] == [1800, 36000]
    assert _offset_time(stops[0]["start_time"]) == departure + 8 * HOUR
    assert _offset_time(stops[1]["start_time"]) == departure + 11.5 * HOUR
    assert 0 < stops[0]["distance_from_start_miles"] < stops[1]["distance_from_start_miles"]

    added = timedelta(minutes=30) + 10 * HOUR
    assert _offset_time(route["arrival_time"]) == _offset_time(plain_route["arrival_time"]) + added
    for with_stops, without in zip(route["checkpoints"], plain_route["checkpoints"], strict=True):
        eta, plain_eta = _offset_time(with_stops["eta"]), _offset_time(without["eta"])
        if plain_eta <= departure + 8 * HOUR:
            assert eta == plain_eta
        elif plain_eta > departure + 11 * HOUR:
            assert eta == plain_eta + added


def test_the_truck_stays_put_during_the_rest(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = _analyze(client, monkeypatch, include_rest_breaks=True)

    positions = data["routes"][0]["positions_by_hour"]
    # The rest runs from +11.5 h to +21.5 h.
    parked = {p["distance_from_start_miles"] for p in positions[12:22]}
    assert parked == {data["routes"][0]["rest_stops"][1]["distance_from_start_miles"]}
    assert positions[22]["distance_from_start_miles"] > positions[21]["distance_from_start_miles"]


def test_the_driving_limit_notice_says_the_breaks_are_approximate(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    message = _warning(_analyze(client, monkeypatch, include_rest_breaks=True), "driving_limit")[
        "message"
    ]
    assert "include approximate rest breaks" in message
    assert "not a compliance plan" in message


def test_the_weather_reaches_the_latest_arrival_with_its_stops(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 45 h of driving: 4 breaks and 4 rests make the arrival 87 h after departure,
    # beyond the 48-hour corridor.
    def long(routes: list[Route]) -> list[Route]:
        return [replace(r, duration_seconds=45 * 3600.0, sections=()) for r in routes]

    _use_routing(monkeypatch, StubRouting(long))
    weather = FakeWeather()
    data = _analyze(client, monkeypatch, weather, include_rest_breaks=True)

    arrival = max(_offset_time(r["arrival_time"]) for r in data["routes"])
    assert arrival == _departure() + 87 * HOUR
    ((_, _, end),) = weather.calls
    assert end >= arrival.astimezone(UTC)
    assert data["routes"][0]["checkpoints"][-1]["risk"]["overall"] != "Unknown"


# --- Weather budget and cache ------------------------------------------------------------------


@pytest.mark.parametrize("budget", [250, 120])
def test_weather_locations_stay_within_the_budget_in_one_call(
    client: APIClient, monkeypatch: pytest.MonkeyPatch, settings: Any, budget: int
) -> None:
    settings.WEATHER_LOCATION_BUDGET = budget
    weather = FakeWeather()
    data = _analyze(client, monkeypatch, weather, checkpoint_interval_miles=10)

    (call,) = weather.calls
    cells, start, end = call
    assert len(cells) == len(set(cells)) <= budget
    departure_hour = _departure().astimezone(UTC).replace(minute=0)
    assert start == departure_hour
    assert end >= departure_hour + timedelta(hours=48)
    assert len(data["corridor"]["points"]) <= budget
    if budget == 120:
        assert "weather_grid" in _codes(data)


def test_a_budget_too_small_for_the_checkpoints_is_refused_with_422(
    client: APIClient, monkeypatch: pytest.MonkeyPatch, settings: Any
) -> None:
    settings.WEATHER_LOCATION_BUDGET = 1
    _use_weather(monkeypatch, FakeWeather())

    response = _post(client, _body())

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "cannot_analyze"


class _FakeResponse:
    def __init__(self, body: object) -> None:
        self.status_code = 200
        self.headers: dict[str, str] = {}
        self._body = body

    def json(self) -> object:
        return self._body


class _SyntheticOpenMeteo:
    """An HTTP session answering Open-Meteo requests with calm weather; counts calls."""

    def __init__(self) -> None:
        self.calls = 0
        self._lock = threading.Lock()

    def get(self, url: str, params: Mapping[str, str], timeout: float) -> _FakeResponse:
        with self._lock:
            self.calls += 1
        start = datetime.strptime(params["start_hour"], _STAMP)
        end = datetime.strptime(params["end_hour"], _STAMP)
        hours = int((end - start) / timedelta(hours=1)) + 1
        location = {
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
                **{name: [1.0] * hours for name in HOURLY_VARIABLES},
            },
        }
        count = len(params["latitude"].split(","))
        return _FakeResponse([location] * count if count > 1 else location)


def test_a_repeated_request_is_served_from_the_weather_cache(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = _SyntheticOpenMeteo()
    weather = OpenMeteoWeatherProvider(session, caches["default"])  # type: ignore[arg-type]
    first = _analyze(client, monkeypatch, weather)  # type: ignore[arg-type]
    calls_after_first = session.calls
    second = _analyze(client, monkeypatch, weather)  # type: ignore[arg-type]

    assert calls_after_first >= 1
    assert session.calls == calls_after_first  # no new weather requests
    assert second == first


# --- Compression (DEV-33) ----------------------------------------------------------------------


def test_the_analysis_is_gzipped_for_a_client_that_accepts_it(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_weather(monkeypatch, FakeWeather())
    plain = _post(client, _body())
    zipped = client.post(URL, _body(), format="json", HTTP_ACCEPT_ENCODING="gzip, deflate, br")

    assert zipped.status_code == 200
    assert zipped["Content-Encoding"] == "gzip"
    # Caches must keep the plain and the gzipped answer apart.
    assert "Accept-Encoding" in zipped["Vary"]
    data = json.loads(gzip.decompress(zipped.content))
    jsonschema.validate(data, SCHEMA)
    assert data["routes"] == plain.json()["routes"]
    assert len(zipped.content) < len(plain.content) / 3


def test_the_analysis_is_plain_for_a_client_that_does_not_accept_gzip(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_weather(monkeypatch, FakeWeather())

    response = _post(client, _body())

    assert response.status_code == 200
    assert not response.has_header("Content-Encoding")
    jsonschema.validate(response.json(), SCHEMA)


def test_an_error_is_gzipped_too_when_it_is_large_enough(client: APIClient) -> None:
    # Several field errors together pass the middleware's 200-byte threshold.
    body = _body(load_weight_lb=0, checkpoint_interval_miles=7, departure_time="soon")

    response = client.post(URL, body, format="json", HTTP_ACCEPT_ENCODING="gzip")

    assert response.status_code == 400
    assert response["Content-Encoding"] == "gzip"
    assert json.loads(gzip.decompress(response.content))["error"]["code"] == "invalid_request"


# --- Routing failures --------------------------------------------------------------------------


def test_routing_timeout_is_503(client: APIClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _use_routing(monkeypatch, StubRouting(error=ProviderTimeoutError("TomTom timed out")))
    weather = FakeWeather()
    _use_weather(monkeypatch, weather)

    response = _post(client, _body())

    assert response.status_code == 503
    assert response.json() == {
        "error": {"code": "provider_unavailable", "message": "TomTom timed out"}
    }
    assert weather.calls == []  # nothing fetched for a failed analysis


def test_no_route_between_the_places_is_422(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_weather(monkeypatch, FakeWeather())
    springfield = {"label": "Springfield, MO", "lat": 37.2089, "lon": -93.2923}

    response = _post(client, _body(destination=springfield))  # not in the dev fixture

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "no_route"


def test_an_empty_route_list_is_treated_as_no_route(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_routing(monkeypatch, StubRouting(lambda routes: []))
    _use_weather(monkeypatch, FakeWeather())

    response = _post(client, _body())

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "no_route"


def test_unexpected_routing_response_is_502(
    client: APIClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _use_routing(monkeypatch, StubRouting(error=BadResponseError("garbled payload")))
    _use_weather(monkeypatch, FakeWeather())

    response = _post(client, _body())

    assert response.status_code == 502
    assert "garbled" not in response.json()["error"]["message"]


def test_stage_timings_are_logged(
    client: APIClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("INFO", logger="trips.services.analyze_trip")
    _analyze(client, monkeypatch)

    (record,) = [r for r in caplog.records if r.getMessage().startswith("analyze_trip:")]
    message = record.getMessage()
    for stage in ("routes=", "weather_grid=", "weather_fetch=", "risk_and_ranking=", "total="):
        assert stage in message


# --- Request validation (400) ------------------------------------------------------------------

TORONTO = {"label": "Toronto, ON", "lat": 43.6532, "lon": -79.3832}
MEXICO_CITY = {"label": "Mexico City", "lat": 19.4326, "lon": -99.1332}


def _invalid_cases() -> list[Any]:
    departure = _departure()
    cases: list[tuple[str, dict[str, Any], str, str]] = [
        ("missing origin", {"origin": None}, "origin", "This field may not be null."),
        (
            "rest breaks as a string",
            {"include_rest_breaks": "true"},
            "include_rest_breaks",
            "Must be true or false.",
        ),
        (
            "rest breaks as a number",
            {"include_rest_breaks": 1},
            "include_rest_breaks",
            "Must be true or false.",
        ),
        (
            "origin outside the US",
            {"origin": TORONTO},
            "origin",
            "Choose a place in the United States",
        ),
        (
            "destination outside the US",
            {"destination": MEXICO_CITY},
            "destination",
            "Choose a place in the United States",
        ),
        (
            "blank label",
            {"origin": {**CHICAGO, "label": "  "}},
            "origin.label",
            "This field may not be blank.",
        ),
        (
            "latitude out of range",
            {"origin": {**CHICAGO, "lat": 91}},
            "origin.lat",
            "Ensure this value is less than or equal to 90.",
        ),
        (
            "latitude as text",
            {"origin": {**CHICAGO, "lat": "41.9"}},
            "origin.lat",
            "A valid number is required.",
        ),
        (
            "missing longitude",
            {"destination": {"label": "Denver, CO", "lat": 39.7}},
            "destination.lon",
            "This field is required.",
        ),
        (
            "same place",
            {"destination": {**CHICAGO, "label": "Chicago Loop", "lat": 41.88}},
            "destination",
            "Destination must be at least 1 mile from the origin",
        ),
        (
            "departure without offset",
            {"departure_time": departure.replace(tzinfo=None).isoformat()},
            "departure_time",
            "Departure time must include a UTC offset, such as -06:00",
        ),
        (
            "departure not a time",
            {"departure_time": "tomorrow 8am"},
            "departure_time",
            "Enter the departure time as ISO 8601",
        ),
        (
            "offset of another zone",
            {"departure_time": departure.astimezone(ZoneInfo("America/New_York")).isoformat()},
            "departure_time",
            "Departure offset does not match origin time zone (America/Chicago",
        ),
        (
            "departure in the past",
            {"departure_time": (departure - timedelta(hours=3)).isoformat()},
            "departure_time",
            "Departure time must not be more than 15 minutes in the past",
        ),
        (
            "departure too far ahead",
            {"departure_time": (departure + timedelta(days=8)).isoformat()},
            "departure_time",
            "Departure time must be within the next 7 days",
        ),
        (
            "zero load",
            {"load_weight_lb": 0},
            "load_weight_lb",
            "Load weight must be more than 0 lb",
        ),
        (
            "negative load",
            {"load_weight_lb": -5},
            "load_weight_lb",
            "Load weight must be more than 0 lb",
        ),
        (
            "load over the cap",
            {"load_weight_lb": 200001},
            "load_weight_lb",
            "Load weight must be at most 200,000 lb",
        ),
        (
            "load as text",
            {"load_weight_lb": "35000"},
            "load_weight_lb",
            "A valid number is required.",
        ),
        (
            "load as boolean",
            {"load_weight_lb": True},
            "load_weight_lb",
            "A valid number is required.",
        ),
        (
            "unsupported interval",
            {"checkpoint_interval_miles": 20},
            "checkpoint_interval_miles",
            "Checkpoint interval must be 10, 25 or 50 miles",
        ),
        (
            "missing interval",
            {"checkpoint_interval_miles": None},
            "checkpoint_interval_miles",
            "This field may not be null.",
        ),
    ]
    return [
        pytest.param(changes, field, message, id=name) for name, changes, field, message in cases
    ]


@pytest.mark.parametrize(("changes", "field", "message"), _invalid_cases())
def test_invalid_requests_are_400_with_a_field_message(
    client: APIClient,
    monkeypatch: pytest.MonkeyPatch,
    changes: dict[str, Any],
    field: str,
    message: str,
) -> None:
    weather = FakeWeather()
    _use_weather(monkeypatch, weather)

    response = _post(client, _body(**changes))

    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == "invalid_request"
    assert list(error["fields"]) == [field]
    assert error["fields"][field][0].startswith(message)
    assert error["message"] == error["fields"][field][0]
    assert weather.calls == []


def test_problems_in_several_fields_are_reported_together(client: APIClient) -> None:
    naive = _departure().replace(tzinfo=None).isoformat()
    response = _post(client, _body(origin=TORONTO, departure_time=naive))

    assert response.status_code == 400
    fields = response.json()["error"]["fields"]
    assert fields["origin"] == ["Choose a place in the United States"]
    assert fields["departure_time"] == ["Departure time must include a UTC offset, such as -06:00"]


def test_missing_fields_are_all_reported(client: APIClient) -> None:
    response = _post(client, {})

    assert response.status_code == 400
    assert set(response.json()["error"]["fields"]) == {
        "origin",
        "destination",
        "departure_time",
        "load_weight_lb",
        "checkpoint_interval_miles",
    }


def test_a_body_that_is_not_an_object_is_400(client: APIClient) -> None:
    response = _post(client, [1, 2])

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"


def test_malformed_json_gets_the_shared_error_format(client: APIClient) -> None:
    response = client.post(URL, "{not json", content_type="application/json")

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "parse_error"


def test_get_is_405_in_the_shared_error_format(client: APIClient) -> None:
    response = client.get(URL)

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"
    assert "POST" in response["Allow"]
