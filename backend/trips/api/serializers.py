"""Request validation and response shapes for the HTTP API."""

from typing import Any

from rest_framework import serializers

from trips.services.places import PlaceSuggestion, normalise_query

GEOCODE_QUERY_MIN_LENGTH = 3
GEOCODE_QUERY_MAX_LENGTH = 100


class GeocodeQuerySerializer(serializers.Serializer[dict[str, Any]]):
    """``?q=``: 3-100 characters after trimming, with at least one letter or digit."""

    q = serializers.CharField(
        trim_whitespace=True,
        min_length=GEOCODE_QUERY_MIN_LENGTH,
        max_length=GEOCODE_QUERY_MAX_LENGTH,
        error_messages={
            "required": "Enter a place to search for",
            "blank": "Enter a place to search for",
            "min_length": f"Enter at least {GEOCODE_QUERY_MIN_LENGTH} characters",
            "max_length": f"Enter at most {GEOCODE_QUERY_MAX_LENGTH} characters",
        },
    )

    def validate_q(self, value: str) -> str:
        if not any(ch.isalnum() for ch in value):
            raise serializers.ValidationError("Enter a place name, not only symbols")
        return normalise_query(value)


def place_suggestion_json(place: PlaceSuggestion) -> dict[str, Any]:
    return {
        "id": place.id,
        "label": place.label,
        "state": place.state_code,
        "lat": place.lat,
        "lon": place.lon,
        "timezone": place.timezone,
    }
