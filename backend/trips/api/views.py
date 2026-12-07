"""HTTP layer. Views stay thin: validate input, call a service, serialize output."""

from django.core.cache import caches
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from trips.api.errors import provider_error_response, validation_error_response
from trips.api.serializers import GeocodeQuerySerializer, place_suggestion_json
from trips.providers.errors import ProviderError
from trips.providers.factory import get_geocoding_provider
from trips.services.places import suggest_places


class HealthView(APIView):
    """Liveness check for uptime monitoring (spec v1.1 §I). Touches no external provider."""

    def get(self, request: Request) -> Response:
        return Response({"status": "ok"})


class GeocodeView(APIView):
    """``GET /api/geocode/?q=<text>``: up to 5 US places with their time zones.

    200 ``{"results": [{"id", "label", "state", "lat", "lon", "timezone"}]}``;
    400 for an invalid query; 503/502 when the geocoding provider fails.
    """

    def get(self, request: Request) -> Response:
        query = GeocodeQuerySerializer(data=request.query_params)
        if not query.is_valid():
            return validation_error_response(query.errors)
        try:
            places = suggest_places(
                query.validated_data["q"], get_geocoding_provider(), caches["default"]
            )
        except ProviderError as exc:
            return provider_error_response(exc)
        return Response({"results": [place_suggestion_json(p) for p in places]})
