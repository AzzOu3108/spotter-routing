"""TomTom geocoding adapter for the US-only origin and destination search.

Uses the Geocoding endpoint (``/search/2/geocode``), which has the larger free quota.
``typeahead`` is deliberately not sent: it is deprecated there and returns HTTP 400
(found in the DEV-16 spike). Results outside the US are dropped even though the
request already asks for US results only.
"""

import logging
import re
from typing import TypeGuard
from urllib.parse import quote

from trips.domain.errors import DomainError
from trips.domain.models import LatLon, Place
from trips.providers.errors import BadResponseError
from trips.providers.tomtom_client import TomTomClient

MIN_QUERY_LENGTH = 3
_STATE_CODE = re.compile(r"[A-Z]{2}")

logger = logging.getLogger(__name__)


class TomTomGeocodingProvider:
    """``GeocodingProvider`` backed by the TomTom Geocoding API."""

    def __init__(self, client: TomTomClient) -> None:
        self._client = client

    def search(self, query: str, limit: int) -> list[Place]:
        if limit < 1:
            raise ValueError(f"limit must be at least 1, got {limit}")
        text = " ".join(query.split())
        if len(text) < MIN_QUERY_LENGTH:
            return []  # too short to be useful; saves quota
        payload = self._client.get(
            # quote(safe="") keeps "/", "?" and "#" in the query from changing the URL.
            f"/search/2/geocode/{quote(text, safe='')}.json",
            [("countrySet", "US"), ("limit", str(limit))],
            endpoint="/search/2/geocode",  # the path holds what the user typed; keep it out of logs
        )
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise BadResponseError("TomTom geocoding response has no results list")
        places = [place for raw in payload["results"] if (place := _us_place(raw)) is not None]
        return places[:limit]


def _us_place(raw: object) -> Place | None:
    """A ``Place`` for a usable US result; ``None`` for anything else."""
    if not isinstance(raw, dict):
        return None
    address, position = raw.get("address"), raw.get("position")
    if not isinstance(address, dict) or not isinstance(position, dict):
        return None
    if address.get("countryCode") != "US":
        return None  # defensive: countrySet=US is a request, not a guarantee
    label, state = address.get("freeformAddress"), address.get("countrySubdivisionCode")
    lat, lon = position.get("lat"), position.get("lon")
    if not (isinstance(label, str) and isinstance(state, str) and _STATE_CODE.fullmatch(state)):
        return None
    if not (_is_number(lat) and _is_number(lon)):
        return None
    try:
        return Place(label=label, state_code=state, position=LatLon(float(lat), float(lon)))
    except DomainError:
        logger.debug("skipping a TomTom geocoding result with invalid values")
        return None


def _is_number(value: object) -> TypeGuard[float]:
    return isinstance(value, int | float) and not isinstance(value, bool)
