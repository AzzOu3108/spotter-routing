"""HTTP layer. Views stay thin: validate input, call a service, serialize output."""

from django.conf import settings
from django.core.cache import caches
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from trips.api.analysis_json import analysis_json
from trips.api.errors import (
    domain_error_response,
    provider_error_response,
    validation_error_response,
)
from trips.api.serializers import (
    AnalyzeTripRequestSerializer,
    GeocodeQuerySerializer,
    place_suggestion_json,
)
from trips.domain.errors import DomainError
from trips.providers.errors import ProviderError
from trips.providers.factory import (
    get_geocoding_provider,
    get_routing_provider,
    get_weather_provider,
)
from trips.services.analyze_trip import analyze_trip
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


class AnalyzeTripView(APIView):
    """``POST /api/trips/analyze/``: routes, weather risk, ranking and corridor.

    200 with the analysis (``warnings`` lists partial results); 400 for invalid
    input; 422 when no route exists or the trip cannot be analysed; 503/502 when
    the routing provider fails. A weather outage still returns 200, with every risk
    Unknown and a warning.
    """

    def post(self, request: Request) -> Response:
        body = AnalyzeTripRequestSerializer(data=request.data)
        if not body.is_valid():
            return validation_error_response(body.errors)
        try:
            analysis = analyze_trip(
                body.trip_request(),
                get_routing_provider(),
                get_weather_provider(),
                weather_location_budget=settings.WEATHER_LOCATION_BUDGET,
            )
        except ProviderError as exc:
            return provider_error_response(exc)
        except DomainError as exc:
            return domain_error_response(exc)
        return Response(analysis_json(analysis))
