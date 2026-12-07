"""DEV FIXTURE geocoder: a fixed list of US places.

DEVELOPMENT AND TESTS ONLY (spec v1.0 §16), used with the dev fixture routing
provider. It holds the ends of the recorded trips (Chicago, Denver, Milwaukee) and
three Springfields, so the UI can be tried with a name shared by several states.
Coordinates come from the recorded TomTom routing and geocoding responses.
"""

from trips.domain.models import LatLon, Place

FIXTURE_PLACES = (
    Place("Chicago, IL", "IL", LatLon(41.8781, -87.6298)),
    Place("Denver, CO", "CO", LatLon(39.7392, -104.9903)),
    Place("Milwaukee, WI", "WI", LatLon(43.0389, -87.9065)),
    Place("Springfield, IL", "IL", LatLon(39.79936, -89.643624)),
    Place("Springfield, MO", "MO", LatLon(37.215521, -93.292361)),
    Place("Springfield, MA", "MA", LatLon(42.102051, -72.585757)),
)


class FixtureGeocodingProvider:
    """``GeocodingProvider`` that matches the start of a fixture place's label."""

    def search(self, query: str, limit: int) -> list[Place]:
        if limit < 1:
            raise ValueError(f"limit must be at least 1, got {limit}")
        needle = " ".join(query.split()).casefold()
        if not needle:
            return []
        return [p for p in FIXTURE_PLACES if p.label.casefold().startswith(needle)][:limit]
