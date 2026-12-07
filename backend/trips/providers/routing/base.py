"""The routing provider interface the analysis depends on (spec v1.0 §4)."""

from datetime import datetime
from typing import Protocol

from trips.domain.models import LatLon, Route

# Shown with every analysis whose routes come from the dev fixture (spec v1.0 §16).
DEV_FIXTURE_WARNING = "DEV FIXTURE: not real truck routing"


class RoutingProvider(Protocol):
    """Finds candidate truck routes between two points."""

    def get_routes(
        self,
        origin: LatLon,
        destination: LatLon,
        departure_utc: datetime,
        load_weight_lb: float,
        via: LatLon | None = None,
    ) -> list[Route]:
        """Return the provider's routes, best first, with the provider's distances.

        ``departure_utc`` is timezone-aware; ``load_weight_lb`` is the truck's load.
        ``via`` forces the route through one extra point (used to build an
        alternative when the provider returns fewer routes than needed).

        Raises ``NoRouteError`` when there is no route between the points and
        ``ProviderError`` when the provider fails.
        """
        ...
