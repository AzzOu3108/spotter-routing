"""Tests for the forecasts the browser fetches itself (DEV-35)."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from django.core.cache import caches

from trips.domain.models import HourlyForecast, LatLon
from trips.providers.errors import ProviderUnavailableError
from trips.providers.factory import get_weather_provider
from trips.providers.weather.open_meteo import (
    HOURLY_VARIABLES,
    OpenMeteoWeatherProvider,
    expected_times,
    last_forecast_hour,
)
from trips.providers.weather.supplied import SuppliedWeatherProvider

START = datetime(2026, 12, 8, 15, tzinfo=UTC)
END = START + timedelta(hours=4)
NOW = START
A, B, C = LatLon(41.9, -87.6), LatLon(41.0, -95.0), LatLon(39.7, -105.0)


def location(start: datetime = START, end: datetime = END, wind: float = 12.0) -> dict[str, Any]:
    """A valid Open-Meteo location answer, as the browser sends it."""
    times = expected_times(start, end)
    values = {name: [0.0] * len(times) for name in HOURLY_VARIABLES}
    values["wind_speed_10m"] = [wind] * len(times)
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
        "hourly": {"time": times, **values},
    }


class FakeFallback:
    """The server's own provider: wind 99 everywhere, or ``error``; records calls."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[LatLon, ...]] = []

    def get_hourly(
        self, cells: Sequence[LatLon], start_utc: datetime, end_utc: datetime
    ) -> dict[LatLon, HourlyForecast | None]:
        self.calls.append(tuple(cells))
        if self.error is not None:
            raise self.error
        hours = int((end_utc - start_utc) / timedelta(hours=1)) + 1
        zero = (0.0,) * hours
        return {
            c: HourlyForecast(start_utc, (99.0,) * hours, zero, zero, zero, zero) for c in cells
        }


def _provider(supplied: dict[LatLon, object], fallback: FakeFallback) -> SuppliedWeatherProvider:
    return SuppliedWeatherProvider(supplied, fallback, clock=lambda: NOW)


def test_supplied_forecasts_are_used_and_the_server_fetches_nothing() -> None:
    fallback = FakeFallback()

    result = _provider({A: location(wind=12.0), B: location(wind=30.0)}, fallback).get_hourly(
        [A, B], START, END
    )

    assert fallback.calls == []
    assert result[A] is not None and result[A].wind_speed_mph == (12.0,) * 5
    assert result[B] is not None and result[B].wind_speed_mph == (30.0,) * 5
    assert result[A].first_hour_utc == START


def test_only_cells_the_browser_did_not_send_are_fetched_by_the_server() -> None:
    fallback = FakeFallback()

    result = _provider({A: location()}, fallback).get_hourly([A, B, C], START, END)

    assert fallback.calls == [(B, C)]
    assert result[B] is not None and result[B].wind_speed_mph[0] == 99.0


def _wrong_units() -> dict[str, Any]:
    raw = location()
    raw["hourly_units"]["wind_speed_10m"] = "km/h"
    return raw


def _other_hours() -> dict[str, Any]:
    return location(START + timedelta(hours=1), END + timedelta(hours=1))


def _text_value() -> dict[str, Any]:
    raw = location()
    raw["hourly"]["rain"][0] = "0.1"
    return raw


def _local_time() -> dict[str, Any]:
    return {**location(), "utc_offset_seconds": -21600}


@pytest.mark.parametrize(
    "raw",
    [_wrong_units(), _other_hours(), _text_value(), _local_time(), {}, "not an object"],
    ids=["units", "hours", "text value", "local time", "empty", "string"],
)
def test_a_supplied_forecast_that_fails_the_checks_is_fetched_by_the_server(raw: object) -> None:
    fallback = FakeFallback()

    result = _provider({A: raw, B: location()}, fallback).get_hourly([A, B], START, END)

    assert fallback.calls == [(A,)]
    assert result[A] is not None and result[A].wind_speed_mph[0] == 99.0


def test_a_server_failure_leaves_only_the_missing_cells_unknown() -> None:
    fallback = FakeFallback(ProviderUnavailableError("down"))

    result = _provider({A: location()}, fallback).get_hourly([A, B], START, END)

    assert result[A] is not None
    assert result[B] is None


def test_with_nothing_supplied_a_server_failure_is_raised() -> None:
    # The analysis then says why the weather is missing (DEV-35's first fix).
    fallback = FakeFallback(ProviderUnavailableError("down"))

    with pytest.raises(ProviderUnavailableError):
        _provider({}, fallback).get_hourly([A, B], START, END)


def test_duplicate_cells_are_read_once() -> None:
    fallback = FakeFallback()

    result = _provider({}, fallback).get_hourly([A, A, B], START, END)

    assert fallback.calls == [(A, B)]
    assert list(result) == [A, B]


def test_no_cells_asks_nothing() -> None:
    fallback = FakeFallback()

    assert _provider({}, fallback).get_hourly([], START, END) == {}
    assert fallback.calls == []


def test_a_window_past_the_horizon_asks_nothing() -> None:
    fallback = FakeFallback()
    late = last_forecast_hour(NOW) + timedelta(hours=1)

    result = _provider({A: location()}, fallback).get_hourly([A], late, late)

    assert result == {A: None}
    assert fallback.calls == []


def test_the_window_is_clamped_to_the_horizon_like_the_servers() -> None:
    last = last_forecast_hour(NOW)
    start = last - timedelta(hours=2)

    result = _provider({A: location(start, last)}, FakeFallback()).get_hourly(
        [A], start, last + timedelta(hours=10)
    )

    assert result[A] is not None and len(result[A].wind_speed_mph) == 3


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (START.replace(tzinfo=None), END),
        (START + timedelta(minutes=30), END),
        (END, START),
    ],
    ids=["naive", "not on the hour", "reversed"],
)
def test_invalid_windows_are_rejected(start: datetime, end: datetime) -> None:
    with pytest.raises(ValueError, match="start_utc|end_utc"):
        _provider({}, FakeFallback()).get_hourly([A], start, end)


def test_supplied_forecasts_never_reach_the_shared_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    # One visitor's data must never reach another visitor's analysis.
    cache = caches["default"]
    cache.clear()
    window_start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    window_end = window_start + timedelta(hours=2)
    provider = get_weather_provider({A: location(window_start, window_end, wind=77.0)})
    assert isinstance(provider, SuppliedWeatherProvider)
    try:
        provider.get_hourly([A], window_start, window_end)
        assert cache._cache == {}  # type: ignore[attr-defined]  # LocMemCache's store
    finally:
        cache.clear()


def test_the_factory_builds_the_servers_provider_without_supplied_forecasts() -> None:
    assert isinstance(get_weather_provider(), OpenMeteoWeatherProvider)
    assert isinstance(get_weather_provider(None), OpenMeteoWeatherProvider)
    assert isinstance(get_weather_provider({}), SuppliedWeatherProvider)
