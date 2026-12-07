"""Errors raised by provider adapters, independent of any one provider."""


class ProviderError(Exception):
    """An external provider failed or answered with something we cannot use."""


class NoRouteError(ProviderError):
    """The provider has no route between the requested places.

    The message is safe to show to the user (the API returns it with a 400).
    """
