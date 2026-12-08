"""Open-Meteo hourly forecast adapter (no API key needed).

Facts this adapter relies on, checked against the live API on 2026-12-07:

* With ``wind_speed_unit=mph`` and ``precipitation_unit=inch`` the units are
  ``mp/h`` and ``inch`` (snowfall too). Units are validated on every response, so a
  change upstream raises instead of being misread.
* Per Open-Meteo's documentation, ``rain``, ``showers`` and ``snowfall`` are sums of
  the preceding hour, ``wind_speed_10m`` is instantaneous and ``wind_gusts_10m`` is
  the maximum of the preceding hour (fetched for display only).
* Several comma-separated coordinates return a list in request order; one returns
  an object. URLs with ~1,000 locations fail (HTTP 414), so requests are chunked.
* ``start_hour``/``end_hour`` include both ends. Hours past the forecast horizon
  (today's UTC midnight + 16 days) are refused with HTTP 400, so the window is
  clamped to the horizon and later hours are simply missing from the series.
* Each location counts as at least one call toward the rate limit (about 600 per
  minute triggered HTTP 429), so results are cached per cell and window.
"""

import itertools
import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

import requests

from trips.domain.errors import DomainError
from trips.domain.models import HourlyForecast, LatLon
from trips.providers.errors import BadResponseError, ProviderError
from trips.providers.http import get_json

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
PROVIDER_NAME = "Open-Meteo"
# wind_gusts_10m is for display only (spec v1.1 §F); the risk rules do not use it.
HOURLY_VARIABLES = ("wind_speed_10m", "rain", "showers", "snowfall", "wind_gusts_10m")
EXPECTED_UNITS = {
    "time": "iso8601",
    "wind_speed_10m": "mp/h",
    "rain": "inch",
    "showers": "inch",
    "snowfall": "inch",
    "wind_gusts_10m": "mp/h",
}
MAX_LOCATIONS_PER_REQUEST = 200
MAX_PARALLEL_REQUESTS = 4
FORECAST_HORIZON_DAYS = 16
CACHE_TTL_SECONDS = 45 * 60  # spec v1.1 §F
_HOUR = timedelta(hours=1)
_STAMP_FORMAT = "%Y-%m-%dT%H:%M"

logger = logging.getLogger(__name__)


class ForecastCache(Protocol):
    """The part of Django's cache API the adapter uses."""

    def get_many(self, keys: Iterable[str]) -> Mapping[str, object]: ...

    def set_many(self, data: Mapping[str, object], timeout: float | None) -> object: ...


def _utc_now() -> datetime:
    return datetime.now(UTC)


class OpenMeteoWeatherProvider:
    """``WeatherProvider`` backed by the Open-Meteo forecast API."""

    def __init__(
        self,
        session: requests.Session,
        cache: ForecastCache,
        *,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._session = session
        self._cache = cache
        self._clock = clock

    def get_hourly(
        self, cells: Sequence[LatLon], start_utc: datetime, end_utc: datetime
    ) -> dict[LatLon, HourlyForecast | None]:
        result: dict[LatLon, HourlyForecast | None] = dict.fromkeys(cells)  # de-duplicated
        window = fetch_window(start_utc, end_utc, self._clock())
        if not result or window is None:
            return result  # nothing to fetch, or the whole window is past the horizon
        start, end = window

        keys = {cell: _cache_key(cell, start, end) for cell in result}
        cached = self._cache.get_many(list(keys.values()))
        missing: list[LatLon] = []
        for cell, key in keys.items():
            hit = cached.get(key)
            if isinstance(hit, HourlyForecast):
                result[cell] = hit
            else:
                missing.append(cell)
        if not missing:
            return result

        fetched, errors = self._fetch(missing, start, end)
        if errors and not fetched and len(missing) == len(result):
            raise errors[0]  # nothing at all to show: let the caller report the failure
        result.update(fetched)
        self._cache.set_many({keys[c]: f for c, f in fetched.items()}, CACHE_TTL_SECONDS)
        return result

    def _fetch(
        self, cells: list[LatLon], start: datetime, end: datetime
    ) -> tuple[dict[LatLon, HourlyForecast], list[ProviderError]]:
        """Fetch chunks in parallel; a failed chunk leaves its cells unknown."""
        chunks = chunk_cells(cells)
        fetched: dict[LatLon, HourlyForecast] = {}
        errors: list[ProviderError] = []
        with ThreadPoolExecutor(max_workers=min(len(chunks), MAX_PARALLEL_REQUESTS)) as pool:
            futures = [pool.submit(self._fetch_chunk, chunk, start, end) for chunk in chunks]
            for chunk, future in zip(chunks, futures, strict=True):
                try:
                    forecasts = future.result()
                except ProviderError as exc:
                    logger.warning(
                        "%s: no forecast for %d cells (%s)", PROVIDER_NAME, len(chunk), exc
                    )
                    errors.append(exc)
                    continue
                fetched.update(zip(chunk, forecasts, strict=True))
        return fetched, errors

    def _fetch_chunk(
        self, cells: Sequence[LatLon], start: datetime, end: datetime
    ) -> list[HourlyForecast]:
        params = request_params(cells, start, end)
        payload = get_json(self._session, FORECAST_URL, params, provider=PROVIDER_NAME)
        locations = payload if isinstance(payload, list) else [payload]
        if len(locations) != len(cells):
            raise BadResponseError(
                f"{PROVIDER_NAME} returned {len(locations)} locations for {len(cells)} requested"
            )
        times = expected_times(start, end)
        return [parse_location(location, start, times) for location in locations]


@dataclass(frozen=True, slots=True)
class ForecastRequest:
    """One Open-Meteo request: ``FORECAST_URL`` with ``params``, for ``cells`` in order."""

    cells: tuple[LatLon, ...]
    params: dict[str, str]


def forecast_requests(
    cells: Sequence[LatLon], start_utc: datetime, end_utc: datetime, now: datetime
) -> list[ForecastRequest]:
    """The requests that fetch these cells' forecasts, for a client to make (DEV-35).

    The same requests this adapter makes: same chunks, same window clamped to the
    horizon. Empty when there is nothing to fetch.
    """
    window = fetch_window(start_utc, end_utc, now)
    if window is None:
        return []
    start, end = window
    return [
        ForecastRequest(chunk, request_params(chunk, start, end))
        for chunk in chunk_cells(list(dict.fromkeys(cells)))
    ]


def fetch_window(
    start_utc: datetime, end_utc: datetime, now: datetime
) -> tuple[datetime, datetime] | None:
    """The hours to request, in UTC, or ``None`` when all of them are past the horizon.

    Raises ``ValueError`` when a bound is naive or not on the hour, or the window is
    reversed.
    """
    start = on_the_hour_utc("start_utc", start_utc)
    end = on_the_hour_utc("end_utc", end_utc)
    if end < start:
        raise ValueError("end_utc must not be before start_utc")
    end = min(end, last_forecast_hour(now))
    return None if end < start else (start, end)


def chunk_cells(cells: Sequence[LatLon]) -> list[tuple[LatLon, ...]]:
    """Cells in request-sized groups: a URL with ~1,000 locations fails (HTTP 414)."""
    return list(itertools.batched(cells, MAX_LOCATIONS_PER_REQUEST, strict=False))


def request_params(cells: Sequence[LatLon], start: datetime, end: datetime) -> dict[str, str]:
    """The query string for one request: these cells, from ``start`` to ``end`` (UTC).

    Used by this adapter and sent to the browser, which fetches the forecasts itself
    (DEV-35), so both ask for exactly the same data.
    """
    return {
        "latitude": ",".join(str(c.lat) for c in cells),
        "longitude": ",".join(str(c.lon) for c in cells),
        "hourly": ",".join(HOURLY_VARIABLES),
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timezone": "GMT",
        "start_hour": start.strftime(_STAMP_FORMAT),
        "end_hour": end.strftime(_STAMP_FORMAT),
    }


def expected_times(start: datetime, end: datetime) -> list[str]:
    """The ``hourly.time`` list a response for this window must carry."""
    hour_count = (end - start) // _HOUR + 1
    return [(start + i * _HOUR).strftime(_STAMP_FORMAT) for i in range(hour_count)]


def parse_location(raw: object, start: datetime, times: list[str]) -> HourlyForecast:
    """Validate one location's response and turn it into an ``HourlyForecast``.

    Nulls stay ``None`` (unknown); they are never replaced by zero.
    """
    if not isinstance(raw, dict):
        raise BadResponseError(f"{PROVIDER_NAME} location data is not an object")
    if raw.get("utc_offset_seconds") != 0:
        raise BadResponseError(f"{PROVIDER_NAME} answered in a time zone other than UTC")
    units, hourly = raw.get("hourly_units"), raw.get("hourly")
    if not isinstance(units, dict) or not isinstance(hourly, dict):
        raise BadResponseError(f"{PROVIDER_NAME} response has no hourly data")
    for name, unit in EXPECTED_UNITS.items():
        if units.get(name) != unit:
            raise BadResponseError(
                f"{PROVIDER_NAME} sent '{name}' in {units.get(name)!r}, expected {unit!r}"
            )
    if hourly.get("time") != times:
        raise BadResponseError(f"{PROVIDER_NAME} returned other hours than requested")

    series = {name: _series(hourly.get(name), len(times), name) for name in HOURLY_VARIABLES}
    try:
        return HourlyForecast(
            first_hour_utc=start,
            wind_speed_mph=series["wind_speed_10m"],
            rain_in_per_hr=series["rain"],
            showers_in_per_hr=series["showers"],
            snowfall_in_per_hr=series["snowfall"],
            wind_gusts_mph=series["wind_gusts_10m"],
        )
    except DomainError as exc:
        raise BadResponseError(f"{PROVIDER_NAME} forecast is unusable: {exc}") from exc


def last_forecast_hour(now: datetime) -> datetime:
    """The last hour Open-Meteo forecasts: today's UTC midnight + 16 days - 1 hour."""
    midnight = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight + timedelta(days=FORECAST_HORIZON_DAYS) - _HOUR


def _series(values: object, length: int, name: str) -> tuple[float | None, ...]:
    if not isinstance(values, list) or len(values) != length:
        raise BadResponseError(f"{PROVIDER_NAME} '{name}' series has the wrong length")
    parsed: list[float | None] = []
    for value in values:
        if value is None:
            parsed.append(None)
        elif isinstance(value, int | float) and not isinstance(value, bool):
            parsed.append(float(value))
        else:
            raise BadResponseError(f"{PROVIDER_NAME} '{name}' has a non-numeric value")
    return tuple(parsed)


def on_the_hour_utc(name: str, value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    utc = value.astimezone(UTC)
    if (utc.minute, utc.second, utc.microsecond) != (0, 0, 0):
        raise ValueError(f"{name} must be on the hour")
    return utc


def _cache_key(cell: LatLon, start: datetime, end: datetime) -> str:
    return (
        f"open-meteo:v1:{cell.lat},{cell.lon}:"
        f"{start.strftime('%Y%m%d%H')}-{end.strftime('%Y%m%d%H')}"
    )
