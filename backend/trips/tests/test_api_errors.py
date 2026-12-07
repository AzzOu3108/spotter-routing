"""Tests for the shared JSON error format (trips.api.errors)."""

import pytest
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework.exceptions import Throttled

from trips.api.errors import (
    api_exception_handler,
    domain_error_response,
    error_response,
    provider_error_response,
    validation_error_response,
)
from trips.domain.errors import DomainError
from trips.providers.errors import (
    BadResponseError,
    NoRouteError,
    ProviderError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
)


@pytest.mark.parametrize(
    ("error", "status", "code", "message"),
    [
        (NoRouteError("No truck route was found"), 422, "no_route", "No truck route was found"),
        (RateLimitedError("quota exceeded"), 503, "provider_unavailable", "quota exceeded"),
        (ProviderUnavailableError("down"), 503, "provider_unavailable", "down"),
        (ProviderTimeoutError("slow"), 503, "provider_unavailable", "slow"),
        (BadResponseError("secret detail"), 502, "provider_error", "unexpected response"),
        (ProviderError("secret detail"), 502, "provider_error", "unexpected response"),
    ],
)
def test_provider_errors_map_to_status_and_code(
    error: ProviderError, status: int, code: str, message: str
) -> None:
    response = provider_error_response(error)
    assert response.status_code == status
    assert response.data["error"]["code"] == code
    assert message in response.data["error"]["message"]
    assert "secret detail" not in response.data["error"]["message"]


def test_error_body_has_fields_only_when_given() -> None:
    assert error_response(400, "x", "y").data == {"error": {"code": "x", "message": "y"}}
    assert error_response(400, "x", "y", {"q": ["bad"]}).data["error"]["fields"] == {"q": ["bad"]}


def test_validation_errors_use_the_first_problem_as_the_message() -> None:
    response = validation_error_response({"q": ["Too short", "Other"], "limit": ["Bad"]})
    assert response.status_code == 400
    assert response.data["error"] == {
        "code": "invalid_request",
        "message": "Too short",
        "fields": {"q": ["Too short", "Other"], "limit": ["Bad"]},
    }


def test_nested_errors_get_dotted_field_names() -> None:
    response = validation_error_response(
        {
            "origin": {"lat": ["Too big"], "non_field_errors": ["Choose a US place"]},
            "load_weight_lb": ["Bad"],
        }
    )
    assert response.data["error"]["fields"] == {
        "origin.lat": ["Too big"],
        "origin": ["Choose a US place"],
        "load_weight_lb": ["Bad"],
    }
    assert response.data["error"]["message"] == "Too big"


def test_top_level_problems_keep_their_key_and_plain_strings_are_wrapped() -> None:
    response = validation_error_response({"non_field_errors": ["Expected an object"], "x": "y"})
    assert response.data["error"]["fields"] == {
        "non_field_errors": ["Expected an object"],
        "x": ["y"],
    }


def test_domain_errors_are_422_with_their_message() -> None:
    response = domain_error_response(DomainError("too many checkpoints"))
    assert response.status_code == 422
    assert response.data == {"error": {"code": "cannot_analyze", "message": "too many checkpoints"}}


def test_drf_exceptions_use_the_shared_format_and_keep_retry_headers() -> None:
    response = api_exception_handler(Throttled(wait=30), {})
    assert response is not None
    assert response.status_code == 429
    assert response.data["error"]["code"] == "throttled"
    assert response["Retry-After"] == "30"


def test_non_drf_exceptions_are_left_to_django() -> None:
    assert api_exception_handler(RuntimeError("boom"), {}) is None


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [(Http404(), 404, "not_found"), (DjangoPermissionDenied(), 403, "permission_denied")],
)
def test_django_404_and_403_use_the_shared_format(error: Exception, status: int, code: str) -> None:
    response = api_exception_handler(error, {})
    assert response is not None
    assert response.status_code == status
    assert response.data["error"]["code"] == code
