"""HTTP layer. Views stay thin: validate input, call a service, serialize output."""

from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView


class HealthView(APIView):
    """Liveness check for uptime monitoring (spec v1.1 §I). Touches no external provider."""

    def get(self, request: Request) -> Response:
        return Response({"status": "ok"})
