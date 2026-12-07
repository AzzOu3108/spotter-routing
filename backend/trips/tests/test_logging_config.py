"""Every handler that can emit Django or application logs must redact secrets."""

import logging

import pytest

from config.logging_filters import RedactSecretsFilter


@pytest.mark.parametrize("logger_name", ["", "django", "django.request", "django.server", "trips"])
def test_all_effective_handlers_redact_secrets(logger_name: str) -> None:
    logger: logging.Logger | None = logging.getLogger(logger_name)
    handlers: list[logging.Handler] = []
    while logger is not None:
        # Ignore the capture handlers pytest itself attaches during the test run.
        handlers.extend(h for h in logger.handlers if not type(h).__module__.startswith("_pytest"))
        logger = logger.parent if logger.propagate else None

    assert handlers, f"no handlers reached from logger {logger_name!r}"
    for handler in handlers:
        assert any(isinstance(f, RedactSecretsFilter) for f in handler.filters), (
            f"handler {handler!r} on path of {logger_name!r} does not redact secrets"
        )
