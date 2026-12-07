"""Logging filter that removes secret values from every log record.

Defence in depth: provider code must never log keys in the first place, but if a
provider URL or error message containing a key reaches a logger, it is redacted here.
"""

import logging

from django.conf import settings

REDACTED = "<REDACTED>"


class RedactSecretsFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        secrets = [s for s in getattr(settings, "LOG_REDACTED_VALUES", []) if s]
        if not secrets:
            return True
        record.msg = _redact(record.getMessage(), secrets)
        record.args = None
        if record.exc_info:
            # Pre-render the traceback so formatters use the redacted text
            # (logging.Formatter only renders exc_info when exc_text is empty).
            record.exc_text = _redact(logging.Formatter().formatException(record.exc_info), secrets)
        return True


def _redact(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        text = text.replace(secret, REDACTED)
    return text
