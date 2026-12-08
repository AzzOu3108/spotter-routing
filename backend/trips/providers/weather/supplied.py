"""Forecasts the browser fetched from Open-Meteo itself (DEV-35).

Open-Meteo's free tier counts calls per IP address. A free host's outgoing addresses
are shared with many other apps, so the server's own requests are refused (HTTP 429)
most of the time, while a visitor's browser has an address of its own. The browser
asks ``POST /api/trips/weather-plan/`` which requests to make, makes them, and sends
the answers back with the analysis request.

The answers come from the client, so they are checked exactly like the server's own:
same units, same hours, numbers only (``open_meteo.parse_location``). A cell with no
answer, or one that fails the checks, is fetched by the fallback provider. Supplied
data is never written to the shared cache, so one visitor's data never reaches
another visitor's analysis.
"""

import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime

from trips.domain.models import HourlyForecast, LatLon
from trips.providers.errors import BadResponseError, ProviderError
from trips.providers.weather.base import WeatherProvider
from trips.providers.weather.open_meteo import expected_times, fetch_window, parse_location

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class SuppliedWeatherProvider:
    """``WeatherProvider`` that reads the browser's Open-Meteo answers first."""

    def __init__(
        self,
        supplied: Mapping[LatLon, object],
        fallback: WeatherProvider,
        *,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._supplied = supplied
        self._fallback = fallback
        self._clock = clock

    def get_hourly(
        self, cells: Sequence[LatLon], start_utc: datetime, end_utc: datetime
    ) -> dict[LatLon, HourlyForecast | None]:
        result: dict[LatLon, HourlyForecast | None] = dict.fromkeys(cells)  # de-duplicated
        window = fetch_window(start_utc, end_utc, self._clock())
        if not result or window is None:
            return result
        start, end = window
        times = expected_times(start, end)

        missing: list[LatLon] = []
        rejected = 0
        for cell in result:
            raw = self._supplied.get(cell)
            if raw is None:
                missing.append(cell)
                continue
            try:
                result[cell] = parse_location(raw, start, times)
            except BadResponseError:
                rejected += 1
                missing.append(cell)
        if rejected:
            logger.warning("supplied weather: %d cells failed the checks", rejected)
        if not missing:
            return result

        try:
            result.update(self._fallback.get_hourly(missing, start_utc, end_utc))
        except ProviderError as exc:
            if len(missing) == len(result):
                raise  # nothing at all to show: let the caller report the failure
            logger.warning("supplied weather: no fallback for %d cells (%s)", len(missing), exc)
        return result
