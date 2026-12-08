"""Request validation for the HTTP API.

Shape and range checks live here; the business rules they apply (US-only places,
departure-time window, supported intervals) are domain functions, so the rules are
defined once.
"""

from datetime import datetime
from typing import Any

from django.conf import settings
from django.utils import timezone
from rest_framework import serializers

from trips.domain.checkpoints import SUPPORTED_INTERVALS_MILES
from trips.domain.errors import DomainError
from trips.domain.geo import haversine_miles
from trips.domain.models import LatLon
from trips.domain.timezones import us_timezone_at, validate_departure
from trips.services.analyze_trip import TripEndpoint, TripRequest
from trips.services.places import PlaceSuggestion, normalise_query

GEOCODE_QUERY_MIN_LENGTH = 3
GEOCODE_QUERY_MAX_LENGTH = 100

PLACE_LABEL_MAX_LENGTH = 200
# IMPLEMENTATION DECISION: a sanity cap well above any legal US truck load
# (80,000 lb gross without a permit), so typos like 350000 are caught.
MAX_LOAD_WEIGHT_LB = 200_000
MIN_TRIP_MILES = 1.0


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


class JsonNumberField(serializers.FloatField):
    """A finite JSON number. Strings and booleans are refused, not converted."""

    def to_internal_value(self, data: Any) -> float:
        if isinstance(data, bool) or not isinstance(data, int | float):
            self.fail("invalid")
        return float(super().to_internal_value(data))


class JsonBooleanField(serializers.BooleanField):
    """A JSON ``true`` or ``false``. Strings and numbers are refused, not converted."""

    default_error_messages = {"invalid": "Must be true or false."}

    def to_internal_value(self, data: Any) -> bool:
        if not isinstance(data, bool):
            self.fail("invalid")
        return data


class TripPlaceSerializer(serializers.Serializer[dict[str, Any]]):
    """A place picked from the suggestions: ``{"label", "lat", "lon"}``.

    IMPLEMENTATION DECISION: the backend does not geocode the label again; it
    checks that the coordinates are in the US and finds their time zone.
    """

    label = serializers.CharField(trim_whitespace=True, max_length=PLACE_LABEL_MAX_LENGTH)
    lat = JsonNumberField(min_value=-90, max_value=90)
    lon = JsonNumberField(min_value=-180, max_value=180)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        zone = us_timezone_at(LatLon(attrs["lat"], attrs["lon"]))
        if zone is None:
            raise serializers.ValidationError("Choose a place in the United States")
        return {**attrs, "timezone": zone}


class SuppliedForecastSerializer(serializers.Serializer[dict[str, Any]]):
    """One Open-Meteo location answer the browser fetched (DEV-35).

    Only the shape is checked here. The forecast itself is checked like the server's
    own answers when it is used (``providers/weather/supplied.py``), and one that fails
    is replaced, not refused, so a single bad cell never fails the whole analysis.
    """

    lat = JsonNumberField(min_value=-90, max_value=90)
    lon = JsonNumberField(min_value=-180, max_value=180)
    forecast = serializers.DictField()


class AnalyzeTripRequestSerializer(serializers.Serializer[dict[str, Any]]):
    """Body of ``POST /api/trips/analyze/`` and ``POST /api/trips/weather-plan/``.

    Spec v1.0 §10, places as objects. ``weather_forecasts`` is optional: the
    forecasts the browser fetched for the cells ``weather-plan`` listed (DEV-35).
    """

    origin = TripPlaceSerializer()
    destination = TripPlaceSerializer()
    departure_time = serializers.CharField(
        error_messages={"blank": "Enter a departure time"},
    )
    load_weight_lb = JsonNumberField(
        max_value=MAX_LOAD_WEIGHT_LB,
        error_messages={"max_value": f"Load weight must be at most {MAX_LOAD_WEIGHT_LB:,} lb"},
    )
    checkpoint_interval_miles = serializers.ChoiceField(
        choices=SUPPORTED_INTERVALS_MILES,
        error_messages={
            "invalid_choice": "Checkpoint interval must be 10, 25 or 50 miles",
        },
    )
    # DEV-28: approximate rest breaks in the ETAs; off when left out.
    include_rest_breaks = JsonBooleanField(required=False, default=False)

    weather_forecasts = SuppliedForecastSerializer(many=True, required=False)

    def validate_weather_forecasts(self, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        budget = int(settings.WEATHER_LOCATION_BUDGET)
        if len(value) > budget:
            raise serializers.ValidationError(f"Send at most {budget} weather forecasts")
        return value

    def validate_departure_time(self, value: str) -> datetime:
        try:
            departure = datetime.fromisoformat(value)
        except ValueError:
            raise serializers.ValidationError(
                "Enter the departure time as ISO 8601, such as 2026-12-08T08:00:00-06:00"
            ) from None
        if departure.tzinfo is None:
            raise serializers.ValidationError(
                "Departure time must include a UTC offset, such as -06:00"
            )
        return departure

    def validate_load_weight_lb(self, value: float) -> float:
        if value <= 0:
            raise serializers.ValidationError("Load weight must be more than 0 lb")
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        origin, destination = attrs["origin"], attrs["destination"]
        if haversine_miles(_position(origin), _position(destination)) < MIN_TRIP_MILES:
            raise serializers.ValidationError(
                {"destination": ["Destination must be at least 1 mile from the origin"]}
            )
        try:
            validate_departure(attrs["departure_time"], origin["timezone"], timezone.now())
        except DomainError as exc:
            raise serializers.ValidationError({"departure_time": [str(exc)]}) from None
        return attrs

    def trip_request(self) -> TripRequest:
        data = self.validated_data
        return TripRequest(
            origin=TripEndpoint(data["origin"]["label"], _position(data["origin"])),
            destination=TripEndpoint(data["destination"]["label"], _position(data["destination"])),
            origin_timezone=data["origin"]["timezone"],
            departure=data["departure_time"],
            load_weight_lb=data["load_weight_lb"],
            checkpoint_interval_miles=int(data["checkpoint_interval_miles"]),
            include_rest_breaks=data["include_rest_breaks"],
        )

    def supplied_forecasts(self) -> dict[LatLon, object] | None:
        """The browser's forecasts by cell, or ``None`` when it sent none."""
        supplied = self.validated_data.get("weather_forecasts")
        if supplied is None:
            return None
        return {_position(item): item["forecast"] for item in supplied}


def _position(place: dict[str, Any]) -> LatLon:
    return LatLon(place["lat"], place["lon"])
