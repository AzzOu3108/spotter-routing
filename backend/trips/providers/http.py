"""Shared HTTP plumbing for provider adapters: timeouts, one retry, typed errors.

Secrets: provider URLs can carry an API key in the query string (TomTom), so URLs,
query parameters and ``requests`` exception texts (which include the full URL) are
never put in log messages or in the errors raised here. Logs name only the
provider, the path and the outcome.
"""

import functools
import logging
import math
import time
from collections.abc import Mapping
from urllib.parse import urlsplit

import requests

from trips.providers.errors import (
    BadResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitedError,
)

DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_BACKOFF_SECONDS = 1.0
MAX_RETRY_AFTER_SECONDS = 5.0
USER_AGENT = "spotter-routing/0.1"

logger = logging.getLogger(__name__)


@functools.cache
def shared_session() -> requests.Session:
    """One pooled session per process, so connections to a provider are reused."""
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    return session


def get_json(
    session: requests.Session,
    url: str,
    params: Mapping[str, str],
    *,
    provider: str,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    retries: int = 1,
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
) -> object:
    """GET ``url`` and return the decoded JSON body.

    Retries up to ``retries`` times on HTTP 429, HTTP 5xx and connection errors,
    waiting ``backoff_seconds`` (or the provider's ``Retry-After``, capped at
    5 s) between attempts. Timeouts are not retried: the analysis has a time budget.

    Raises ``RateLimitedError``, ``ProviderUnavailableError``,
    ``ProviderTimeoutError`` or ``BadResponseError``.
    """
    if retries < 0:
        raise ValueError(f"retries must be >= 0, got {retries}")
    path = urlsplit(url).path
    for attempt in range(retries + 1):
        started = time.perf_counter()
        try:
            response = session.get(url, params=params, timeout=timeout_seconds)
        except requests.Timeout:
            logger.warning("%s GET %s timed out after %.0f s", provider, path, timeout_seconds)
            # "from None": the requests exception text contains the full URL.
            raise ProviderTimeoutError(f"{provider} did not answer in time") from None
        except requests.RequestException as exc:
            logger.warning("%s GET %s failed: %s", provider, path, type(exc).__name__)
            error: Exception = ProviderUnavailableError(f"{provider} could not be reached")
            wait = backoff_seconds
        else:
            elapsed_ms = (time.perf_counter() - started) * 1000
            status = response.status_code
            logger.info("%s GET %s -> %s in %.0f ms", provider, path, status, elapsed_ms)
            if status == 429:
                error = RateLimitedError(f"{provider} rate limit reached; try again shortly")
                wait = _retry_after(response, backoff_seconds)
            elif status >= 500:
                error = ProviderUnavailableError(f"{provider} had a server error (HTTP {status})")
                wait = backoff_seconds
            elif status >= 400:
                logger.warning("%s rejected a request (HTTP %s)", provider, status)
                raise BadResponseError(f"{provider} rejected the request (HTTP {status})")
            else:
                return _decode(response, provider)
        if attempt < retries:
            time.sleep(wait)
    raise error


def _decode(response: requests.Response, provider: str) -> object:
    try:
        body: object = response.json()
    except ValueError:
        raise BadResponseError(f"{provider} sent a response that is not JSON") from None
    return body


def _retry_after(response: requests.Response, default: float) -> float:
    """The provider's ``Retry-After`` in seconds (capped), or ``default``."""
    try:
        seconds = float(response.headers.get("Retry-After", ""))
    except ValueError:
        return default
    if not math.isfinite(seconds):
        return default
    return min(max(seconds, 0.0), MAX_RETRY_AFTER_SECONDS)
