"""DEV FIXTURE routing provider: replays recorded TomTom truck routes.

DEVELOPMENT AND TESTS ONLY (spec v1.0 §16). It lets the analysis and the frontend run
end to end without a routing API key. The responses were recorded once from the
TomTom Routing API (truck profile, 3 alternatives) during the DEV-16 spike and are
replayed through the same parser as the real adapter. Every route is marked
``RouteSource.DEV_FIXTURE`` so the API can label the result. Startup refuses this
provider when DEBUG is off (see ``config/settings.py``).

The recordings do not change with the requested departure time or load. Trips that
were not recorded are refused, never invented.
"""

import functools
import gzip
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from trips.domain.geo import haversine_miles
from trips.domain.models import LatLon, Route, RouteSource
from trips.providers.errors import NoRouteError, ProviderError
from trips.providers.routing.tomtom_parser import parse_routes

FIXTURE_DIR = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "providers" / "tomtom"
NO_FIXTURE_MESSAGE = "Dev fixture has no route for this pair"
# A request matches a recording when both ends are this close to the recorded ends,
# so a geocoded city centre a few blocks away still finds the recorded trip.
MATCH_RADIUS_MILES = 15.0


@dataclass(frozen=True, slots=True)
class RecordedTrip:
    origin: LatLon
    destination: LatLon
    file_name: str


_CHICAGO = LatLon(41.8781, -87.6298)
_DENVER = LatLon(39.7392, -104.9903)
_MILWAUKEE = LatLon(43.0389, -87.9065)
RECORDED_TRIPS = (
    RecordedTrip(_CHICAGO, _DENVER, "tomtom_chi_den_truck_alt2_progress.json.gz"),
    RecordedTrip(_CHICAGO, _MILWAUKEE, "tomtom_chi_mke_truck_alt2.json.gz"),
)


class FixtureRoutingProvider:
    """``RoutingProvider`` that returns recorded routes for the recorded trips only."""

    def __init__(self, fixture_dir: Path = FIXTURE_DIR) -> None:
        self._fixture_dir = fixture_dir

    def get_routes(
        self,
        origin: LatLon,
        destination: LatLon,
        departure_utc: datetime,
        load_weight_lb: float,
        via: LatLon | None = None,
    ) -> list[Route]:
        if departure_utc.tzinfo is None or departure_utc.utcoffset() is None:
            raise ValueError("departure_utc must be timezone-aware")
        if via is not None:
            raise NoRouteError(f"{NO_FIXTURE_MESSAGE} through a via point")
        trip = next(
            (
                t
                for t in RECORDED_TRIPS
                if haversine_miles(origin, t.origin) <= MATCH_RADIUS_MILES
                and haversine_miles(destination, t.destination) <= MATCH_RADIUS_MILES
            ),
            None,
        )
        if trip is None:
            raise NoRouteError(NO_FIXTURE_MESSAGE)
        return list(_load_routes(self._fixture_dir / trip.file_name))


@functools.cache
def _load_routes(path: Path) -> tuple[Route, ...]:
    """Parse a recording once per process; routes are immutable, so sharing is safe."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as recording:
            payload: object = json.load(recording)
    except (OSError, ValueError) as exc:
        raise ProviderError(f"cannot read dev fixture {path.name}: {exc}") from exc
    return tuple(parse_routes(payload, RouteSource.DEV_FIXTURE))
