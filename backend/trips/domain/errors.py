"""Errors raised by the domain layer."""


class DomainError(ValueError):
    """Input violates a domain rule (e.g. a route with no length, a negative distance).

    One exception type lets the API layer map every domain rejection to a single,
    consistent client error, while the message says exactly which rule was broken.
    """
