"""Tests for the size-limited JSON parser (DEV-35).

Under gunicorn DRF hands the parser the raw request stream, so Django's own size
check never runs; the parser must stop reading at the limit itself.
"""

import io
from typing import Any

import pytest
from rest_framework.exceptions import ParseError

from trips.api.parsers import RequestTooLarge, SizeLimitedJSONParser


class CountingStream(io.BytesIO):
    """Records how many bytes the parser asked for."""

    def __init__(self, data: bytes) -> None:
        super().__init__(data)
        self.asked: list[int | None] = []

    def read(self, size: int | None = -1) -> bytes:
        self.asked.append(size)
        return super().read(size)


def test_a_body_at_the_limit_is_parsed(settings: Any) -> None:
    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = 10
    body = b'{"a": 123}'
    assert len(body) == 10

    assert SizeLimitedJSONParser().parse(io.BytesIO(body)) == {"a": 123}


def test_a_body_over_the_limit_is_refused_without_reading_it_all(settings: Any) -> None:
    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = 10
    stream = CountingStream(b'{"a": "' + b"x" * 10_000 + b'"}')

    with pytest.raises(RequestTooLarge) as caught:
        SizeLimitedJSONParser().parse(stream)

    assert stream.asked == [11]
    assert caught.value.status_code == 413


def test_no_limit_reads_everything(settings: Any) -> None:
    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = None
    body = b'{"a": "' + b"x" * 10_000 + b'"}'

    assert SizeLimitedJSONParser().parse(io.BytesIO(body)) == {"a": "x" * 10_000}


def test_malformed_json_is_still_a_parse_error(settings: Any) -> None:
    settings.DATA_UPLOAD_MAX_MEMORY_SIZE = 100

    with pytest.raises(ParseError):
        SizeLimitedJSONParser().parse(io.BytesIO(b'{"a": '))
