"""The weather provider interface the analysis depends on (spec v1.0 §4)."""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from trips.domain.models import HourlyForecast, LatLon


class WeatherProvider(Protocol):
    """Hourly forecasts for a set of locations over one time window."""

    def get_hourly(
        self, cells: Sequence[LatLon], start_utc: datetime, end_utc: datetime
    ) -> dict[LatLon, HourlyForecast | None]:
        """Forecasts from ``start_utc`` to ``end_utc`` (on the hour, both included).

        Returns one entry per distinct cell. ``None`` means no forecast could be
        fetched for that cell, so its weather is unknown. Hours the provider cannot
        forecast (beyond its horizon) are simply not in the series.

        Raises ``ProviderError`` only when no cell could be fetched at all.
        """
        ...
