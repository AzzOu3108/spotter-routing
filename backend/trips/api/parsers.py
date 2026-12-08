"""A JSON parser that keeps Django's request-size limit.

Django refuses a body larger than ``DATA_UPLOAD_MAX_MEMORY_SIZE`` only when it is read
through ``request.body``. DRF's parsers read the stream directly, so without this
parser a JSON body of any size would be read and decoded. The analysis request
carries the browser's forecasts (DEV-35), several hundred kilobytes, so the limit
matters here.
"""

import io
from collections.abc import Mapping
from typing import IO, Any

from django.conf import settings
from rest_framework import status
from rest_framework.exceptions import APIException
from rest_framework.parsers import JSONParser


class RequestTooLarge(APIException):
    status_code = status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    default_detail = "The request is too large"
    default_code = "request_too_large"


class SizeLimitedJSONParser(JSONParser):
    """``JSONParser`` that reads at most ``DATA_UPLOAD_MAX_MEMORY_SIZE`` bytes."""

    def parse(
        self,
        stream: IO[bytes],
        media_type: str | None = None,
        parser_context: Mapping[str, Any] | None = None,
    ) -> Any:
        limit = settings.DATA_UPLOAD_MAX_MEMORY_SIZE
        if limit is None:
            return super().parse(stream, media_type, parser_context)
        body = stream.read(limit + 1)
        if len(body) > limit:
            raise RequestTooLarge
        return super().parse(io.BytesIO(body), media_type, parser_context)
