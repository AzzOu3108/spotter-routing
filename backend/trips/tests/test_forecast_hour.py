"""Tests for trips.domain.forecast_hour and HourlyForecast (DEV-10)."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from trips.domain.errors import DomainError
from trips.domain.forecast_hour import (
    hour_for_hourly_total,
    hour_for_instantaneous,
    sample_forecast,
)
from trips.domain.models import HourlyForecast


def _utc(hour: int, minute: int = 0, second: int = 0, day: int = 7) -> datetime:
    return datetime(2026, 12, day, hour, minute, second, tzinfo=UTC)


# --- Hour selection rules (spec v1.1 §F) ------------------------------------------------


@pytest.mark.parametrize(
    ("eta", "expected"),
    [
        (_utc(14, 0), _utc(14)),  # exactly on the hour: the hour just completed
        (_utc(14, 0, 1), _utc(15)),
        (_utc(14, 20), _utc(15)),
        (_utc(14, 30), _utc(15)),
        (_utc(14, 40), _utc(15)),
        (_utc(23, 40), _utc(0, day=8)),  # crosses midnight
    ],
)
def test_hourly_totals_use_the_hour_containing_the_eta(eta: datetime, expected: datetime) -> None:
    assert hour_for_hourly_total(eta) == expected


@pytest.mark.parametrize(
    ("eta", "expected"),
    [
        (_utc(14, 0), _utc(14)),
        (_utc(14, 20), _utc(14)),
        (_utc(14, 29, 59), _utc(14)),
        (_utc(14, 30), _utc(15)),  # half past rounds up
        (_utc(14, 40), _utc(15)),
        (_utc(23, 40), _utc(0, day=8)),  # crosses midnight
    ],
)
def test_instantaneous_values_use_the_nearest_hour(eta: datetime, expected: datetime) -> None:
    assert hour_for_instantaneous(eta) == expected


def test_local_etas_are_converted_to_utc_hours() -> None:
    eta = datetime(2026, 12, 7, 8, 20, tzinfo=timezone(timedelta(hours=-6)))  # 14:20 UTC
    assert hour_for_hourly_total(eta) == _utc(15)
    assert hour_for_instantaneous(eta) == _utc(14)
    assert hour_for_hourly_total(eta).utcoffset() == timedelta(0)


@pytest.mark.parametrize("rule", [hour_for_hourly_total, hour_for_instantaneous])
def test_naive_eta_is_rejected(rule: object) -> None:
    with pytest.raises(DomainError, match="timezone-aware"):
        rule(datetime(2026, 12, 7, 14, 20))  # type: ignore[operator]


# --- Sampling a forecast ------------------------------------------------------------------


def _forecast() -> HourlyForecast:
    """Six hours, 12:00-17:00 UTC; every value encodes its hour so lookups are visible."""
    hours = range(12, 18)
    return HourlyForecast(
        first_hour_utc=_utc(12),
        wind_speed_mph=tuple(float(h) for h in hours),
        rain_in_per_hr=tuple(h / 100 for h in hours),
        showers_in_per_hr=tuple(h / 1000 for h in hours),
        snowfall_in_per_hr=tuple(h / 10 for h in hours),
    )


def test_sample_uses_each_variables_own_hour() -> None:
    sample = sample_forecast(_forecast(), _utc(14, 20))
    assert sample.wind_speed_mph == 14.0  # nearest hour: 14:00
    assert sample.rain_in_per_hr == 0.15  # hour ending 15:00
    assert sample.showers_in_per_hr == 0.015
    assert sample.snowfall_in_per_hr == 1.5


def test_eta_past_the_last_forecast_hour_is_unknown_not_the_last_value() -> None:
    late = sample_forecast(_forecast(), _utc(17, 40))  # needs 18:00, not in the data
    assert late.wind_speed_mph is None
    assert late.rain_in_per_hr is None
    assert late.snowfall_in_per_hr is None


def test_partially_covered_eta_keeps_only_the_covered_values() -> None:
    # 17:20: wind uses 17:00 (covered); totals use 18:00 (not covered).
    sample = sample_forecast(_forecast(), _utc(17, 20))
    assert sample.wind_speed_mph == 17.0
    assert (sample.rain_in_per_hr, sample.showers_in_per_hr, sample.snowfall_in_per_hr) == (
        None,
        None,
        None,
    )


def test_eta_before_the_first_forecast_hour_is_unknown() -> None:
    sample = sample_forecast(_forecast(), _utc(11, 0))
    assert sample.wind_speed_mph is None
    assert sample.rain_in_per_hr is None


def test_missing_provider_values_stay_missing() -> None:
    forecast = HourlyForecast(
        first_hour_utc=_utc(12),
        wind_speed_mph=(None, 10.0),
        rain_in_per_hr=(0.0, None),
        showers_in_per_hr=(0.0, 0.0),
        snowfall_in_per_hr=(0.0, 0.0),
    )
    sample = sample_forecast(forecast, _utc(13, 0))
    assert (sample.wind_speed_mph, sample.rain_in_per_hr) == (10.0, None)


# --- HourlyForecast -----------------------------------------------------------------------


def test_index_of() -> None:
    forecast = _forecast()
    assert forecast.hour_count == 6
    assert forecast.index_of(_utc(12)) == 0
    assert forecast.index_of(_utc(17)) == 5
    assert forecast.index_of(_utc(18)) is None
    assert forecast.index_of(_utc(11)) is None
    assert forecast.index_of(_utc(13, 30)) is None  # not on the hour


@pytest.mark.parametrize(
    ("first_hour", "lengths", "message"),
    [
        (datetime(2026, 12, 7, 12, 0), (1, 1, 1, 1), "timezone-aware UTC"),
        (datetime(2026, 12, 7, 12, 0, tzinfo=timezone(timedelta(hours=-6))), (1, 1, 1, 1), "UTC"),
        (_utc(12, 30), (1, 1, 1, 1), "on the hour"),
        (_utc(12), (2, 2, 1, 2), "equal length"),
        (_utc(12), (0, 0, 0, 0), "non-empty"),
    ],
)
def test_forecast_validation(
    first_hour: datetime, lengths: tuple[int, int, int, int], message: str
) -> None:
    wind, rain, showers, snow = ((0.0,) * n for n in lengths)
    with pytest.raises(DomainError, match=message):
        HourlyForecast(first_hour, wind, rain, showers, snow)


# --- Gusts (display only, DEV-20) --------------------------------------------------------


def test_gusts_follow_the_preceding_hour_rule() -> None:
    hours = range(12, 18)
    base = _forecast()
    forecast = HourlyForecast(
        first_hour_utc=base.first_hour_utc,
        wind_speed_mph=base.wind_speed_mph,
        rain_in_per_hr=base.rain_in_per_hr,
        showers_in_per_hr=base.showers_in_per_hr,
        snowfall_in_per_hr=base.snowfall_in_per_hr,
        wind_gusts_mph=tuple(h + 100.0 for h in hours),
    )
    # Gusts are the maximum of the hour ending at the stamp, like rain: 14:20 uses 15:00.
    assert sample_forecast(forecast, _utc(14, 20)).wind_gusts_mph == 115.0
    assert sample_forecast(forecast, _utc(14, 0)).wind_gusts_mph == 114.0
    assert sample_forecast(forecast, _utc(20)).wind_gusts_mph is None  # past the forecast


def test_gusts_are_unknown_when_not_fetched() -> None:
    assert sample_forecast(_forecast(), _utc(14, 20)).wind_gusts_mph is None


def test_gusts_series_must_match_the_other_series() -> None:
    base = _forecast()
    with pytest.raises(DomainError, match="gusts"):
        HourlyForecast(
            first_hour_utc=base.first_hour_utc,
            wind_speed_mph=base.wind_speed_mph,
            rain_in_per_hr=base.rain_in_per_hr,
            showers_in_per_hr=base.showers_in_per_hr,
            snowfall_in_per_hr=base.snowfall_in_per_hr,
            wind_gusts_mph=(1.0,),
        )
