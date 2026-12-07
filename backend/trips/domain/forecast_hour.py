"""Which forecast hour applies at a truck's estimated arrival time (spec v1.1 §F).

Forecast data is hourly, but ETAs fall anywhere inside an hour. The rule depends on
what a value means, so it is defined per kind of variable. Hours are handled in UTC;
the US has only whole-hour offsets, so UTC hours are also local hours.
"""

from datetime import UTC, datetime, timedelta

from trips.domain.errors import DomainError
from trips.domain.models import HourlyForecast, WeatherSample

_HOUR = timedelta(hours=1)
_HALF_HOUR = timedelta(minutes=30)


def hour_for_hourly_total(eta: datetime) -> datetime:
    """Forecast hour for a value accumulated over the hour (rain, showers, snowfall).

    IMPLEMENTATION DECISION (spec v1.1 §F): a total stamped T covers (T - 1h, T], so
    the ETA uses the stamp that closes its hour: 14:20 uses 15:00, while exactly
    14:00 uses 14:00 (the hour 13:00-14:00 it has just driven through).
    """
    utc = _as_utc(eta)
    start_of_hour = _floor_hour(utc)
    return start_of_hour if utc == start_of_hour else start_of_hour + _HOUR


def hour_for_instantaneous(eta: datetime) -> datetime:
    """Forecast hour for a value valid at an instant (wind speed): the nearest hour.

    IMPLEMENTATION DECISION (spec v1.1 §F): 14:20 uses 14:00 and 14:40 uses 15:00;
    exactly half past rounds up (14:30 uses 15:00).
    """
    utc = _as_utc(eta)
    start_of_hour = _floor_hour(utc)
    return start_of_hour + _HOUR if utc - start_of_hour >= _HALF_HOUR else start_of_hour


def sample_forecast(forecast: HourlyForecast, eta: datetime) -> WeatherSample:
    """The forecast values that apply to a truck arriving at ``eta``.

    IMPLEMENTATION DECISION (spec v1.1 §F): a value is ``None`` (unknown) when its
    hour is outside the forecast; a neighbouring hour is never substituted.
    """
    total_index = forecast.index_of(hour_for_hourly_total(eta))
    wind_index = forecast.index_of(hour_for_instantaneous(eta))
    return WeatherSample(
        wind_speed_mph=None if wind_index is None else forecast.wind_speed_mph[wind_index],
        rain_in_per_hr=None if total_index is None else forecast.rain_in_per_hr[total_index],
        showers_in_per_hr=(
            None if total_index is None else forecast.showers_in_per_hr[total_index]
        ),
        snowfall_in_per_hr=(
            None if total_index is None else forecast.snowfall_in_per_hr[total_index]
        ),
        # Gusts are a maximum over the preceding hour, so they follow the rain rule.
        wind_gusts_mph=(
            None
            if total_index is None or not forecast.wind_gusts_mph
            else forecast.wind_gusts_mph[total_index]
        ),
    )


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise DomainError("ETA must be timezone-aware, got a naive datetime")
    return value.astimezone(UTC)


def _floor_hour(value: datetime) -> datetime:
    return value.replace(minute=0, second=0, microsecond=0)
