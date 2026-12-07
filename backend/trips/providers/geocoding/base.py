"""The geocoding interface behind the origin and destination search (spec v1.0 §4)."""

from typing import Protocol

from trips.domain.models import Place


class GeocodingProvider(Protocol):
    """Searches US places by name."""

    def search(self, query: str, limit: int) -> list[Place]:
        """Return up to ``limit`` US places matching ``query``, best match first.

        An empty or blank query returns no places. Raises ``ProviderError`` when the
        provider fails.
        """
        ...
