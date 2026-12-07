"""What the TomTom routing and geocoding adapters share: base URL, key, error mapping.

The API key is sent only as the ``key`` query parameter. The shared HTTP helper
never logs query strings or puts them in errors, and the settings' log filter
redacts the key anywhere else as a second line of defence.
"""

import logging
from collections.abc import Sequence

import requests

from trips.providers.errors import BadResponseError, ProviderUnavailableError, RateLimitedError
from trips.providers.http import get_json

API_BASE_URL = "https://api.tomtom.com"
PROVIDER_NAME = "TomTom"
# Shown to the user (the API answers 503). TomTom answers 403 for an exhausted
# quota and 401 for a key it does not accept; both stop every request.
QUOTA_MESSAGE = "Routing provider quota exceeded or API key rejected; try again later"

logger = logging.getLogger(__name__)


class TomTomClient:
    """GETs TomTom JSON endpoints with the API key and maps quota errors."""

    def __init__(
        self, session: requests.Session, api_key: str, *, base_url: str = API_BASE_URL
    ) -> None:
        if not api_key:
            raise ValueError("a TomTom API key is required")
        self._session = session
        self._api_key = api_key
        self._base_url = base_url

    def get(self, path: str, params: Sequence[tuple[str, str]], *, endpoint: str) -> object:
        """GET ``path`` with the key added. ``endpoint`` names the call in logs.

        Raises ``RateLimitedError`` (HTTP 429) or ``ProviderUnavailableError``
        (HTTP 401/403) with ``QUOTA_MESSAGE``, or the shared HTTP helper's errors.
        """
        try:
            return get_json(
                self._session,
                self._base_url + path,
                [("key", self._api_key), *params],
                provider=PROVIDER_NAME,
                endpoint=endpoint,
            )
        except RateLimitedError:
            raise RateLimitedError(QUOTA_MESSAGE) from None
        except BadResponseError as exc:
            if exc.status_code in (401, 403):
                logger.warning("TomTom refused the API key or quota (HTTP %s)", exc.status_code)
                raise ProviderUnavailableError(QUOTA_MESSAGE) from None
            raise


def error_code(exc: BadResponseError) -> str | None:
    """TomTom's ``detailedError.code`` (such as ``NO_ROUTE_FOUND``), if present."""
    body = exc.body
    if isinstance(body, dict):
        detail = body.get("detailedError")
        if isinstance(detail, dict) and isinstance(detail.get("code"), str):
            return str(detail["code"])
    return None
