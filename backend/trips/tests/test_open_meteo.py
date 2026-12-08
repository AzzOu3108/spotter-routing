"""Tests for the Open-Meteo adapter (DEV-14).

They never call the live API: responses are the recordings in
``fixtures/providers/open_meteo/`` (captured 2026-12-07) or are built by a fake
session from the request parameters.
"""

import copy
import json
import threading
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from django.core.cache import caches

from trips.domain.forecast_hour import sample_forecast
from trips.domain.models import HourlyForecast, LatLon
from trips.providers.errors import BadResponseError, ProviderUnavailableError, RateLimitedError
from trips.providers.factory import get_weather_provider
from trips.providers.weather.open_meteo import (
    CACHE_TTL_SECONDS,
    HOURLY_VARIABLES,
    MAX_LOCATIONS_PER_REQUEST,
    OpenMeteoWeatherProvider,
    forecast_requests,
    last_forecast_hour,
)

RECORDINGS = Path(__file__).parent / "fixtures" / "providers" / "open_meteo"
START = datetime(2026, 12, 7, 15, tzinfo=UTC)  # first hour of the recordings
END = START + timedelta(hours=50)  # last hour of the recordings (51 hours)
CHICAGO = LatLon(41.9, -87.6)
DENVER = LatLon(39.7, -105.0)
_STAMP = "%Y-%m-%dT%H:%M"


def _recording(name: str) -> object:
    return json.loads((RECORDINGS / f"{name}.json").read_text(encoding="utf-8"))


class FakeResponse:
    def __init__(self, status: int, body: object = None) -> None:
        self.status_code = status
        self._body = body
        self.headers: dict[str, str] = {}

    def json(self) -> object:
        return self._body


def _synthetic_location(params: Mapping[str, str]) -> dict[str, object]:
    """A valid Open-Meteo location body for the requested hours (all values zero)."""
    start = datetime.strptime(params["start_hour"], _STAMP).replace(tzinfo=UTC)
    end = datetime.strptime(params["end_hour"], _STAMP).replace(tzinfo=UTC)
    hours = int((end - start) / timedelta(hours=1)) + 1
    times = [(start + timedelta(hours=i)).strftime(_STAMP) for i in range(hours)]
    return {
        "utc_offset_seconds": 0,
        "hourly_units": {
            "time": "iso8601",
            "wind_speed_10m": "mp/h",
            "rain": "inch",
            "showers": "inch",
            "snowfall": "inch",
            "wind_gusts_10m": "mp/h",
        },
        "hourly": {"time": times, **{name: [0.0] * hours for name in HOURLY_VARIABLES}},
    }


def _synthetic(params: Mapping[str, str]) -> FakeResponse:
    count = len(params["latitude"].split(","))
    body = [_synthetic_location(params) for _ in range(count)]
    return FakeResponse(200, body if count > 1 else body[0])


class FakeSession:
    """Answers each GET with ``respond(params)``; thread-safe, records every call."""

    def __init__(self, respond: Callable[[Mapping[str, str]], FakeResponse] = _synthetic) -> None:
        self._respond = respond
        self._lock = threading.Lock()
        self.calls: list[dict[str, str]] = []

    def get(self, url: str, params: Mapping[str, str], timeout: float) -> FakeResponse:
        with self._lock:
            self.calls.append(dict(params))
        return self._respond(params)


def _answer(body: object) -> Callable[[Mapping[str, str]], FakeResponse]:
    return lambda params: FakeResponse(200, copy.deepcopy(body))


class DictCache:
    def __init__(self) -> None:
        self.data: dict[str, object] = {}
        self.timeouts: list[float | None] = []

    def get_many(self, keys: Iterable[str]) -> dict[str, object]:
        return {k: self.data[k] for k in keys if k in self.data}

    def set_many(self, data: Mapping[str, object], timeout: float | None) -> list[str]:
        self.data.update(data)
        self.timeouts.append(timeout)
        return []


def _provider(
    session: FakeSession, cache: object = None, now: datetime = START
) -> OpenMeteoWeatherProvider:
    return OpenMeteoWeatherProvider(
        session,  # type: ignore[arg-type]
        cache if cache is not None else DictCache(),  # type: ignore[arg-type]
        clock=lambda: now,
    )


@pytest.fixture
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("trips.providers.http.time.sleep", lambda seconds: None)


# --- Recorded responses ------------------------------------------------------------------


def test_recorded_multi_location_response_is_parsed_in_request_order() -> None:
    recording = _recording("open_meteo_chi_den_51h")
    session = FakeSession(_answer(recording))
    forecasts = _provider(session).get_hourly([CHICAGO, DENVER], START, END)

    assert list(forecasts) == [CHICAGO, DENVER]
    for cell, raw in zip((CHICAGO, DENVER), recording, strict=True):  # type: ignore[call-overload]
        forecast = forecasts[cell]
        assert isinstance(forecast, HourlyForecast)
        assert forecast.first_hour_utc == START
        assert forecast.hour_count == 51
        assert list(forecast.wind_speed_mph) == raw["hourly"]["wind_speed_10m"]
        assert list(forecast.snowfall_in_per_hr) == raw["hourly"]["snowfall"]
        assert list(forecast.wind_gusts_mph) == raw["hourly"]["wind_gusts_10m"]


def test_request_asks_for_the_right_variables_units_and_window() -> None:
    session = FakeSession(_answer(_recording("open_meteo_chi_den_51h")))
    _provider(session).get_hourly([CHICAGO, DENVER], START, END)

    assert session.calls == [
        {
            "latitude": "41.9,39.7",
            "longitude": "-87.6,-105.0",
            "hourly": "wind_speed_10m,rain,showers,snowfall,wind_gusts_10m",
            "wind_speed_unit": "mph",
            "precipitation_unit": "inch",
            "timezone": "GMT",
            "start_hour": "2026-12-07T15:00",
            "end_hour": "2026-12-09T17:00",
        }
    ]


def test_recorded_single_location_object_is_accepted() -> None:
    session = FakeSession(_answer(_recording("open_meteo_chicago_51h")))
    forecasts = _provider(session).get_hourly([CHICAGO], START, END)
    assert forecasts[CHICAGO] is not None and forecasts[CHICAGO].hour_count == 51


def test_nulls_stay_unknown_and_are_never_zero() -> None:
    recording = _recording("open_meteo_chicago_51h")
    recording["hourly"]["rain"][3] = None  # type: ignore[index]
    recording["hourly"]["wind_speed_10m"][0] = None  # type: ignore[index]
    forecast = _provider(FakeSession(_answer(recording))).get_hourly([CHICAGO], START, END)[CHICAGO]

    assert forecast is not None
    assert forecast.rain_in_per_hr[3] is None
    assert forecast.wind_speed_mph[0] is None


# --- Response validation ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("variable", "unit"),
    [
        ("snowfall", "cm"),
        ("rain", "mm"),
        ("wind_speed_10m", "km/h"),
        ("wind_gusts_10m", "km/h"),
        ("time", "unixtime"),
    ],
)
def test_changed_units_raise_instead_of_being_misread(variable: str, unit: str) -> None:
    recording = _recording("open_meteo_chicago_51h")
    recording["hourly_units"][variable] = unit  # type: ignore[index]

    with pytest.raises(BadResponseError, match=f"'{variable}' in '{unit}'"):
        _provider(FakeSession(_answer(recording))).get_hourly([CHICAGO], START, END)


def _broken(change: Callable[[dict], None]) -> dict:  # type: ignore[type-arg]
    recording = _recording("open_meteo_chicago_51h")
    change(recording)  # type: ignore[arg-type]
    return recording  # type: ignore[return-value]


@pytest.mark.parametrize(
    ("body", "message"),
    [
        (_broken(lambda r: r.update(utc_offset_seconds=3600)), "time zone other than UTC"),
        (_broken(lambda r: r.pop("hourly")), "no hourly data"),
        (_broken(lambda r: r["hourly"]["time"].pop()), "other hours than requested"),
        (_broken(lambda r: r["hourly"]["time"].reverse()), "other hours than requested"),
        (_broken(lambda r: r["hourly"]["rain"].pop()), "'rain' series has the wrong length"),
        (_broken(lambda r: r["hourly"].pop("showers")), "'showers' series has the wrong length"),
        (_broken(lambda r: r["hourly"]["snowfall"].__setitem__(0, "0.1")), "non-numeric"),
        (_broken(lambda r: r["hourly"]["snowfall"].__setitem__(0, True)), "non-numeric"),
        ("not an object", "not an object"),
        ([], "returned 0 locations for 1 requested"),
    ],
)
def test_malformed_responses_raise(body: object, message: str) -> None:
    with pytest.raises(BadResponseError, match=message):
        _provider(FakeSession(_answer(body))).get_hourly([CHICAGO], START, END)


def test_fewer_locations_than_requested_raise() -> None:
    session = FakeSession(_answer([_recording("open_meteo_chicago_51h")]))
    with pytest.raises(BadResponseError, match="returned 1 locations for 2 requested"):
        _provider(session).get_hourly([CHICAGO, DENVER], START, END)


# --- Input handling -------------------------------------------------------------------------


def test_duplicate_cells_are_requested_once() -> None:
    session = FakeSession()
    forecasts = _provider(session).get_hourly([CHICAGO, DENVER, CHICAGO], START, END)

    assert list(forecasts) == [CHICAGO, DENVER]
    assert session.calls[0]["latitude"] == "41.9,39.7"


def test_no_cells_makes_no_request() -> None:
    session = FakeSession()
    assert _provider(session).get_hourly([], START, END) == {}
    assert session.calls == []


@pytest.mark.parametrize(
    ("start", "end", "message"),
    [
        (datetime(2026, 12, 7, 14), END, "timezone-aware"),
        (START.replace(minute=30), END, "on the hour"),
        (START, START - timedelta(hours=1), "must not be before"),
    ],
)
def test_invalid_windows_are_rejected(start: datetime, end: datetime, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        _provider(FakeSession()).get_hourly([CHICAGO], start, end)


def test_window_in_another_time_zone_is_converted_to_utc() -> None:
    session = FakeSession()
    chicago_time = START.astimezone(datetime.fromisoformat("2026-12-07T08:00-06:00").tzinfo)
    _provider(session).get_hourly([CHICAGO], chicago_time, END)
    assert session.calls[0]["start_hour"] == "2026-12-07T15:00"


# --- Forecast horizon ----------------------------------------------------------------------


def test_last_forecast_hour_is_midnight_plus_16_days_minus_one_hour() -> None:
    # Verified live 2026-12-07: 2026-12-22T23:00 accepted, 2026-12-23T00:00 refused.
    assert last_forecast_hour(datetime(2026, 12, 7, 13, 28, tzinfo=UTC)) == datetime(
        2026, 12, 22, 23, tzinfo=UTC
    )


def test_window_past_the_horizon_is_clamped_and_later_hours_are_unknown() -> None:
    session = FakeSession()
    now = datetime(2026, 11, 22, 9, tzinfo=UTC)  # horizon ends 2026-12-07T23:00
    forecast = _provider(session, now=now).get_hourly([CHICAGO], START, END)[CHICAGO]

    assert session.calls[0]["end_hour"] == "2026-12-07T23:00"
    assert forecast is not None and forecast.hour_count == 9  # 15:00-23:00
    late_eta = datetime(2026, 12, 8, 10, tzinfo=UTC)
    assert sample_forecast(forecast, late_eta).wind_speed_mph is None
    assert sample_forecast(forecast, late_eta).rain_in_per_hr is None


def test_window_entirely_past_the_horizon_makes_no_request() -> None:
    session = FakeSession()
    now = START - timedelta(days=20)
    assert _provider(session, now=now).get_hourly([CHICAGO, DENVER], START, END) == {
        CHICAGO: None,
        DENVER: None,
    }
    assert session.calls == []


# --- Caching ----------------------------------------------------------------------------


def test_second_request_for_the_same_cells_makes_no_http_call() -> None:
    session, cache = FakeSession(), DictCache()
    provider = _provider(session, cache)
    first = provider.get_hourly([CHICAGO, DENVER], START, END)
    second = provider.get_hourly([DENVER, CHICAGO], START, END)

    assert len(session.calls) == 1
    assert second == first
    assert cache.timeouts == [CACHE_TTL_SECONDS] and CACHE_TTL_SECONDS == 45 * 60


def test_only_uncached_cells_are_requested() -> None:
    session = FakeSession()
    provider = _provider(session, DictCache())
    provider.get_hourly([CHICAGO], START, END)
    provider.get_hourly([CHICAGO, DENVER], START, END)

    assert [call["latitude"] for call in session.calls] == ["41.9", "39.7"]


def test_another_window_is_cached_separately() -> None:
    session = FakeSession()
    provider = _provider(session, DictCache())
    provider.get_hourly([CHICAGO], START, END)
    provider.get_hourly([CHICAGO], START + timedelta(hours=1), END)
    assert len(session.calls) == 2


def test_forecasts_survive_djangos_cache() -> None:
    cache = caches["default"]
    cache.clear()
    session = FakeSession(_answer(_recording("open_meteo_chi_den_51h")))
    provider = _provider(session, cache)
    first = provider.get_hourly([CHICAGO, DENVER], START, END)
    assert provider.get_hourly([CHICAGO, DENVER], START, END) == first
    assert len(session.calls) == 1
    cache.clear()


# --- Chunking and failures -------------------------------------------------------------------


def _cells(count: int) -> list[LatLon]:
    return [LatLon(30 + i * 0.01, -100.0) for i in range(count)]


def test_large_requests_are_split_into_chunks_of_200() -> None:
    session = FakeSession()
    cells = _cells(450)
    forecasts = _provider(session).get_hourly(cells, START, END)

    sizes = sorted(len(call["latitude"].split(",")) for call in session.calls)
    assert sizes == [50, MAX_LOCATIONS_PER_REQUEST, MAX_LOCATIONS_PER_REQUEST]
    assert list(forecasts) == cells
    assert all(f is not None for f in forecasts.values())


def test_a_failed_chunk_leaves_only_its_cells_unknown(no_sleep: None) -> None:
    cells = _cells(450)
    failing_first_lat = str(cells[200].lat)

    def respond(params: Mapping[str, str]) -> FakeResponse:
        if params["latitude"].startswith(failing_first_lat + ","):
            return FakeResponse(503)
        return _synthetic(params)

    cache = DictCache()
    forecasts = _provider(FakeSession(respond), cache).get_hourly(cells, START, END)

    unknown = [cell for cell, f in forecasts.items() if f is None]
    assert unknown == cells[200:400]
    assert len(cache.data) == 250  # failed cells are not cached


def test_rate_limit_on_every_request_is_retried_once_then_raised(no_sleep: None) -> None:
    session = FakeSession(lambda params: FakeResponse(429))
    with pytest.raises(RateLimitedError):
        _provider(session).get_hourly([CHICAGO, DENVER], START, END)
    assert len(session.calls) == 2  # one retry


def test_total_failure_with_some_cached_cells_returns_what_is_known(no_sleep: None) -> None:
    cache = DictCache()
    _provider(FakeSession(), cache).get_hourly([CHICAGO], START, END)

    failing = FakeSession(lambda params: FakeResponse(500))
    forecasts = _provider(failing, cache).get_hourly([CHICAGO, DENVER], START, END)
    assert forecasts[CHICAGO] is not None and forecasts[DENVER] is None


def test_server_errors_everywhere_raise_unavailable(no_sleep: None) -> None:
    with pytest.raises(ProviderUnavailableError):
        _provider(FakeSession(lambda params: FakeResponse(500))).get_hourly([CHICAGO], START, END)


def test_factory_builds_the_open_meteo_provider() -> None:
    assert isinstance(get_weather_provider(), OpenMeteoWeatherProvider)


# --- Requests the browser makes (DEV-35) ---------------------------------------------------


def test_the_browser_gets_exactly_the_requests_the_server_makes() -> None:
    session = FakeSession()
    cells = _cells(450)
    _provider(session).get_hourly(cells, START, END)

    requests = forecast_requests(cells, START, END, START)

    assert sorted(r.params["latitude"] for r in requests) == sorted(
        call["latitude"] for call in session.calls
    )
    by_latitude = {call["latitude"]: call for call in session.calls}
    assert all(r.params == by_latitude[r.params["latitude"]] for r in requests)
    assert [len(r.cells) for r in requests] == [200, 200, 50]
    assert [c for r in requests for c in r.cells] == cells


def test_each_request_lists_its_cells_in_the_order_open_meteo_answers() -> None:
    (request,) = forecast_requests([CHICAGO, DENVER], START, END, START)

    assert request.cells == (CHICAGO, DENVER)
    assert request.params["latitude"] == "41.9,39.7"
    assert request.params["longitude"] == "-87.6,-105.0"


def test_browser_requests_ask_for_each_cell_once() -> None:
    requests = forecast_requests([CHICAGO, DENVER, CHICAGO], START, END, START)

    assert [r.cells for r in requests] == [(CHICAGO, DENVER)]


def test_browser_requests_stop_at_the_forecast_horizon() -> None:
    last = last_forecast_hour(START)

    (request,) = forecast_requests([CHICAGO], START, last + timedelta(hours=5), START)

    assert request.params["end_hour"] == last.strftime(_STAMP)


def test_no_browser_requests_past_the_horizon_or_without_cells() -> None:
    late = last_forecast_hour(START) + timedelta(hours=1)

    assert forecast_requests([CHICAGO], late, late, START) == []
    assert forecast_requests([], START, END, START) == []
