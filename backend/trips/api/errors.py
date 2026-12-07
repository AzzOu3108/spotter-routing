"""One JSON error format for every endpoint, and the provider-error mapping.

Every error response has the shape::

    {"error": {"code": "<machine code>", "message": "<text for the user>",
               "fields": {"<field>": ["<problem>", ...]}}}

``fields`` is present only for request validation errors.
"""

import logging
from collections.abc import Mapping
from typing import Any

from rest_framework import status
from rest_framework.response import Response

from trips.providers.errors import (
    NoRouteError,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
)

logger = logging.getLogger(__name__)


def error_response(
    http_status: int, code: str, message: str, fields: Mapping[str, Any] | None = None
) -> Response:
    body: dict[str, Any] = {"code": code, "message": message}
    if fields:
        body["fields"] = fields
    return Response({"error": body}, status=http_status)


def validation_error_response(errors: Mapping[str, Any]) -> Response:
    """400 for a DRF serializer's errors; the message is the first problem found."""
    fields = {name: [str(problem) for problem in problems] for name, problems in errors.items()}
    first = next(iter(fields.values()), ["Invalid request"])[0]
    return error_response(status.HTTP_400_BAD_REQUEST, "invalid_request", first, fields)


def provider_error_response(exc: ProviderError) -> Response:
    """Map a provider failure to an HTTP answer the user can act on.

    * No route between the places: 422 (the request is valid, no route exists).
    * Rate limit, quota, timeout or outage: 503 (try again later).
    * Anything else the provider sent that we cannot use: 502, with a generic
      message (details go to the log only).
    """
    if isinstance(exc, NoRouteError):
        return error_response(status.HTTP_422_UNPROCESSABLE_ENTITY, "no_route", str(exc))
    if isinstance(exc, RateLimitedError | ProviderUnavailableError | ProviderTimeoutError):
        return error_response(status.HTTP_503_SERVICE_UNAVAILABLE, "provider_unavailable", str(exc))
    logger.error("unusable provider response: %s", exc)
    return error_response(
        status.HTTP_502_BAD_GATEWAY,
        "provider_error",
        "A data provider sent an unexpected response; please try again",
    )
