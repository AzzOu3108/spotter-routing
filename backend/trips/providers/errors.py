"""Errors raised by provider adapters, independent of any one provider."""


class ProviderError(Exception):
    """An external provider failed or answered with something we cannot use."""


class NoRouteError(ProviderError):
    """The provider has no route between the requested places.

    The message is safe to show to the user (the API returns it with a 400).
    """


class ProviderTimeoutError(ProviderError):
    """The provider did not answer within the timeout."""


class RateLimitedError(ProviderError):
    """The provider refused the request because of its rate limit (HTTP 429)."""


class ProviderUnavailableError(ProviderError):
    """The provider could not be reached or had a server error (HTTP 5xx)."""


class BadResponseError(ProviderError):
    """The provider rejected the request (other HTTP 4xx) or sent an unusable body."""
