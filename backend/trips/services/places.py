"""Use case: suggest US places for the origin and destination fields."""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from trips.domain.models import Place
from trips.domain.timezones import us_timezone_at
from trips.providers.geocoding.base import GeocodingProvider

MAX_SUGGESTIONS = 5
# Spec v1.1 §F and the DEV-16 spike: geocoding quota is monthly, so repeated
# queries are served from the cache for a day.
SUGGESTION_CACHE_SECONDS = 24 * 60 * 60


@dataclass(frozen=True, slots=True)
class PlaceSuggestion:
    """A place the user can pick, with the time zone its departure time is entered in."""

    id: str
    label: str
    state_code: str
    lat: float
    lon: float
    timezone: str


class SuggestionCache(Protocol):
    def get(self, key: str) -> object: ...

    def set(self, key: str, value: object, timeout: float | None) -> object: ...


def normalise_query(query: str) -> str:
    """Trim and collapse whitespace: what is sent to the provider and cached."""
    return " ".join(query.split())


def suggest_places(
    query: str, provider: GeocodingProvider, cache: SuggestionCache
) -> list[PlaceSuggestion]:
    """Up to 5 US places for ``query``, each with its IANA time zone.

    Results are cached for 24 hours by the normalised, case-folded query (empty
    results too, so repeated misses do not use quota). Places that fail the US
    check are dropped. Provider errors propagate and are not cached.
    """
    text = normalise_query(query)
    key = "places:v1:" + hashlib.sha256(text.casefold().encode("utf-8")).hexdigest()
    cached = cache.get(key)
    if isinstance(cached, list):
        return cached

    suggestions = _us_suggestions(provider.search(text, MAX_SUGGESTIONS))
    cache.set(key, suggestions, SUGGESTION_CACHE_SECONDS)
    return suggestions


def _us_suggestions(places: Sequence[Place]) -> list[PlaceSuggestion]:
    suggestions = []
    for place in places:
        timezone = us_timezone_at(place.position)
        if timezone is None:
            continue
        lat, lon = place.position.lat, place.position.lon
        suggestions.append(
            PlaceSuggestion(
                id=_place_id(place.label, lat, lon),
                label=place.label,
                state_code=place.state_code,
                lat=lat,
                lon=lon,
                timezone=timezone,
            )
        )
    return suggestions


def _place_id(label: str, lat: float, lon: float) -> str:
    """A stable id for the same place across requests (the provider's ids are not kept)."""
    return hashlib.sha256(f"{label}|{lat:.6f}|{lon:.6f}".encode()).hexdigest()[:16]
