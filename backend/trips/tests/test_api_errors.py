"""Tests for the shared JSON error format (trips.api.errors)."""

import pytest

from trips.api.errors import error_response, provider_error_response, validation_error_response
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
