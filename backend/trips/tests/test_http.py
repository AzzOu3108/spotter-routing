"""Tests for the shared provider HTTP helper (DEV-14). No network: the session is fake."""

import logging

import pytest
import requests

from trips.providers.errors import (
    BadResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
)
from trips.providers.http import DEFAULT_TIMEOUT_SECONDS, get_json

URL = "https://api.example.test/v1/forecast"
SECRET = "test-secret-key-123"
PARAMS = {"key": SECRET, "q": "chicago"}


class FakeResponse:
    def __init__(self, status: int, body: object = None, headers: dict[str, str] | None = None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}

    def json(self) -> object:
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeSession:
    """Returns (or raises) the queued outcomes in order and records each call."""

    def __init__(self, *outcomes: object) -> None:
        self._outcomes = list(outcomes)
        self.calls: list[tuple[str, dict[str, str], float]] = []

    def get(self, url: str, params: dict[str, str], timeout: float) -> object:
        self.calls.append((url, params, timeout))
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


@pytest.fixture
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    waits: list[float] = []
    monkeypatch.setattr("trips.providers.http.time.sleep", waits.append)
    return waits


def _get(session: FakeSession, **kwargs: object) -> object:
    return get_json(session, URL, PARAMS, provider="TestProvider", **kwargs)  # type: ignore[arg-type]


def test_success_returns_the_decoded_body_with_an_explicit_timeout(sleeps: list[float]) -> None:
    session = FakeSession(FakeResponse(200, {"ok": True}))

    assert _get(session) == {"ok": True}
    assert session.calls == [(URL, PARAMS, DEFAULT_TIMEOUT_SECONDS)]
    assert sleeps == []


@pytest.mark.parametrize("status", [429, 500, 503])
def test_one_retry_after_a_transient_failure(status: int, sleeps: list[float]) -> None:
    session = FakeSession(FakeResponse(status), FakeResponse(200, [1, 2]))

    assert _get(session) == [1, 2]
    assert len(session.calls) == 2
    assert sleeps == [1.0]


def test_rate_limit_twice_raises_rate_limited(sleeps: list[float]) -> None:
    session = FakeSession(FakeResponse(429), FakeResponse(429))

    with pytest.raises(RateLimitedError, match="TestProvider rate limit reached"):
        _get(session)
    assert len(session.calls) == 2


@pytest.mark.parametrize(
    ("retry_after", "wait"),
    [("3", 3.0), ("120", 5.0), ("-4", 0.0), ("soon", 1.0), ("nan", 1.0), ("inf", 1.0)],
)
def test_retry_after_is_honoured_and_capped(
    retry_after: str, wait: float, sleeps: list[float]
) -> None:
    session = FakeSession(
        FakeResponse(429, headers={"Retry-After": retry_after}), FakeResponse(200, {})
    )
    _get(session)
    assert sleeps == [wait]


def test_server_error_twice_raises_unavailable(sleeps: list[float]) -> None:
    session = FakeSession(FakeResponse(502), FakeResponse(503))
    with pytest.raises(ProviderUnavailableError, match=r"server error \(HTTP 503\)"):
        _get(session)


def test_connection_errors_are_retried_then_raised_without_the_url(sleeps: list[float]) -> None:
    leaking = requests.ConnectionError(f"Max retries exceeded with url: /v1?key={SECRET}")
    session = FakeSession(leaking, leaking)

    with pytest.raises(ProviderUnavailableError, match="could not be reached") as caught:
        _get(session)
    assert len(session.calls) == 2
    assert SECRET not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__context__ is None


def test_timeout_is_not_retried_and_hides_the_url(sleeps: list[float]) -> None:
    session = FakeSession(requests.ReadTimeout(f"timed out: /v1?key={SECRET}"))

    with pytest.raises(ProviderTimeoutError, match="did not answer in time") as caught:
        _get(session)
    assert len(session.calls) == 1
    assert caught.value.__cause__ is None and caught.value.__context__ is None


@pytest.mark.parametrize("status", [400, 403, 404, 414])
def test_client_errors_are_not_retried(status: int, sleeps: list[float]) -> None:
    session = FakeSession(FakeResponse(status, {"reason": "bad"}))
    with pytest.raises(BadResponseError, match=f"HTTP {status}"):
        _get(session)
    assert len(session.calls) == 1


def test_client_errors_carry_the_status_and_the_parsed_error_body(sleeps: list[float]) -> None:
    session = FakeSession(FakeResponse(400, {"detailedError": {"code": "NO_ROUTE_FOUND"}}))
    with pytest.raises(BadResponseError) as caught:
        _get(session)
    assert caught.value.status_code == 400
    assert caught.value.body == {"detailedError": {"code": "NO_ROUTE_FOUND"}}


def test_client_error_without_a_json_body_has_no_body(sleeps: list[float]) -> None:
    session = FakeSession(FakeResponse(404, ValueError("not json")))
    with pytest.raises(BadResponseError) as caught:
        _get(session)
    assert (caught.value.status_code, caught.value.body) == (404, None)


def test_repeated_parameters_are_passed_as_pairs(sleeps: list[float]) -> None:
    session = FakeSession(FakeResponse(200, {}))
    pairs = [("rep", "a"), ("rep", "b")]
    get_json(session, URL, pairs, provider="TestProvider")  # type: ignore[arg-type]
    assert session.calls[0][1] == pairs


def test_endpoint_replaces_the_path_in_logs(
    sleeps: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    session = FakeSession(FakeResponse(200, {}))
    with caplog.at_level(logging.INFO, logger="trips.providers.http"):
        get_json(  # type: ignore[arg-type]
            session, URL + "/private-user-text.json", {}, provider="P", endpoint="/geocode"
        )
    assert "P GET /geocode -> 200" in caplog.text
    assert "private-user-text" not in caplog.text


def test_body_that_is_not_json_is_a_bad_response(sleeps: list[float]) -> None:
    session = FakeSession(FakeResponse(200, ValueError("Expecting value")))
    with pytest.raises(BadResponseError, match="not JSON"):
        _get(session)


def test_retries_can_be_disabled(sleeps: list[float]) -> None:
    session = FakeSession(FakeResponse(429))
    with pytest.raises(RateLimitedError):
        _get(session, retries=0)
    assert len(session.calls) == 1 and sleeps == []


def test_negative_retries_are_rejected() -> None:
    with pytest.raises(ValueError, match="retries"):
        _get(FakeSession(), retries=-1)


def test_logs_name_the_path_but_never_the_query(
    sleeps: list[float], caplog: pytest.LogCaptureFixture
) -> None:
    session = FakeSession(
        FakeResponse(429), requests.ConnectionError(f"url: /v1?key={SECRET}"), FakeResponse(200, {})
    )
    with caplog.at_level(logging.INFO, logger="trips.providers.http"):
        _get(session, retries=2)

    assert "TestProvider GET /v1/forecast -> 429" in caplog.text
    assert "TestProvider GET /v1/forecast failed: ConnectionError" in caplog.text
    assert SECRET not in caplog.text
    assert "chicago" not in caplog.text
