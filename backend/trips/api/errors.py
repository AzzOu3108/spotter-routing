"""One JSON error format for every endpoint, and the provider-error mapping.

Every error response has the shape::

    {"error": {"code": "<machine code>", "message": "<text for the user>",
               "fields": {"<field>": ["<problem>", ...]}}}

``fields`` is present only for request validation errors.
"""

import logging
from collections.abc import Iterator, Mapping
from typing import Any

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import RequestDataTooBig
from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import APIException, NotFound, PermissionDenied
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.views import exception_handler

from trips.api.parsers import RequestTooLarge
from trips.domain.errors import DomainError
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
    """400 for a DRF serializer's errors; the message is the first problem found.

    Errors of nested objects get dotted names, such as ``origin.lat``; DRF keys the
    errors of list items by index, so they read ``weather_forecasts.0.lat``. Problems
    with a nested object as a whole are reported under the object's name (``origin``).
    """
    fields = dict(_flatten(errors))
    first = next(iter(fields.values()), ["Invalid request"])[0]
    return error_response(status.HTTP_400_BAD_REQUEST, "invalid_request", first, fields)


def _flatten(errors: Mapping[str, Any], prefix: str = "") -> Iterator[tuple[str, list[str]]]:
    for name, problems in errors.items():
        if name == api_settings.NON_FIELD_ERRORS_KEY and prefix:
            key = prefix.rstrip(".")
        else:
            key = f"{prefix}{name}"
        if isinstance(problems, Mapping):
            yield from _flatten(problems, f"{key}.")
        elif isinstance(problems, list | tuple):
            yield key, [str(problem) for problem in problems]
        else:
            yield key, [str(problems)]


def api_exception_handler(exc: Exception, context: Mapping[str, Any]) -> Response | None:
    """DRF's own errors (malformed JSON, wrong method or media type) in the shared format.

    Any other exception is left to Django, which answers 500 without details.
    """
    if isinstance(exc, Http404):
        exc = NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = PermissionDenied()
    elif isinstance(exc, RequestDataTooBig):
        # Django's own size check, when the body was read before the parser ran.
        exc = RequestTooLarge()
    if not isinstance(exc, APIException):
        return None
    response = exception_handler(exc, context)
    if response is None:  # never for an APIException; kept for the type checker
        return None
    detail = exc.detail
    message = str(detail) if not isinstance(detail, list | dict) else "Invalid request"
    code = exc.get_codes()
    body = error_response(response.status_code, code if isinstance(code, str) else "error", message)
    for header in ("Allow", "Retry-After", "WWW-Authenticate"):
        if header in response:
            body[header] = response[header]
    return body


def domain_error_response(exc: DomainError) -> Response:
    """422 when valid input still cannot be analysed (for example too many checkpoints)."""
    logger.warning("analysis refused by a domain rule: %s", exc)
    return error_response(status.HTTP_422_UNPROCESSABLE_ENTITY, "cannot_analyze", str(exc))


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
