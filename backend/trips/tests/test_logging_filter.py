import logging
import sys

import pytest
from django.test import override_settings

from config.logging_filters import REDACTED, RedactSecretsFilter

SECRET = "s3cr3t-api-key-value"


def _format(record: logging.LogRecord) -> str:
    assert RedactSecretsFilter().filter(record) is True
    return logging.Formatter("%(message)s").format(record)


@override_settings(LOG_REDACTED_VALUES=[SECRET])
def test_secret_in_message_args_is_redacted() -> None:
    record = logging.LogRecord(
        "provider", logging.ERROR, __file__, 1, "GET %s failed", (f"https://x/?key={SECRET}",), None
    )

    output = _format(record)

    assert SECRET not in output
    assert f"key={REDACTED}" in output


@override_settings(LOG_REDACTED_VALUES=[SECRET])
def test_secret_in_exception_traceback_is_redacted() -> None:
    try:
        raise RuntimeError(f"upstream said: bad key {SECRET}")
    except RuntimeError:
        record = logging.LogRecord(
            "provider", logging.ERROR, __file__, 1, "call failed", (), sys.exc_info()
        )

    output = _format(record)

    assert SECRET not in output
    assert "RuntimeError" in output


@pytest.mark.parametrize("values", [[], [""]])
def test_no_configured_secret_leaves_message_untouched(values: list[str]) -> None:
    with override_settings(LOG_REDACTED_VALUES=values):
        record = logging.LogRecord("x", logging.INFO, __file__, 1, "hello %s", ("world",), None)
        assert _format(record) == "hello world"
