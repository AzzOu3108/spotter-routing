"""TomTom truck routing adapter (the provider chosen in the DEV-16 spike).

Request details verified against the live API during the spike and on 2026-12-07:
``travelMode=truck`` with ``vehicleCommercial=true`` and ``vehicleWeight`` in kg,
``maxAlternatives=2`` (the best route plus two alternatives = the 3 routes the
assessment compares), and ``extendedRouteRepresentation`` for per-section times.
A route TomTom cannot find for a truck is reported as such; the adapter never
falls back to car routing.
"""

import math
from datetime import UTC, datetime

from trips.domain.models import LatLon, Route, RouteSource
from trips.providers.errors import BadResponseError, NoRouteError
from trips.providers.routing.tomtom_parser import parse_routes
from trips.providers.tomtom_client import TomTomClient, error_code

KG_PER_LB = 0.45359237
MAX_ALTERNATIVES = 2
# TomTom error codes (HTTP 400) that mean "no truck route", with the message shown.
NO_ROUTE_MESSAGES = {
    "NO_ROUTE_FOUND": "No truck route was found between these places",
    "MAP_MATCHING_FAILURE": "A chosen place is too far from a road the truck can use",
}


class TomTomRoutingProvider:
    """``RoutingProvider`` backed by the TomTom Routing API."""

    def __init__(self, client: TomTomClient) -> None:
        self._client = client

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
        if not (math.isfinite(load_weight_lb) and load_weight_lb > 0):
            raise ValueError(f"load_weight_lb must be a positive number, got {load_weight_lb}")

        stops = [origin, destination] if via is None else [origin, via, destination]
        locations = ":".join(f"{p.lat},{p.lon}" for p in stops)
        params = [
            ("travelMode", "truck"),
            ("vehicleCommercial", "true"),
            ("vehicleWeight", str(round(load_weight_lb * KG_PER_LB))),
            ("departAt", departure_utc.astimezone(UTC).isoformat(timespec="seconds")),
            # A via route is one forced alternative, so it needs no alternatives itself.
            ("maxAlternatives", "0" if via is not None else str(MAX_ALTERNATIVES)),
            ("extendedRouteRepresentation", "travelTime"),
            ("extendedRouteRepresentation", "distance"),
        ]
        try:
            payload = self._client.get(
                f"/routing/1/calculateRoute/{locations}/json",
                params,
                endpoint="/routing/1/calculateRoute",
            )
        except BadResponseError as exc:
            message = NO_ROUTE_MESSAGES.get(error_code(exc) or "")
            if exc.status_code == 400 and message is not None:
                raise NoRouteError(message) from None
            raise
        source = RouteSource.PROVIDER if via is None else RouteSource.VIA_POINT_ALTERNATIVE
        return parse_routes(payload, source)
