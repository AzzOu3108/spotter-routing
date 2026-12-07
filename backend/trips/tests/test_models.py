"""Tests for trips.domain.models (DEV-8)."""

import dataclasses
import math

import pytest

from trips.domain.errors import DomainError
from trips.domain.geo import build_route_geometry
from trips.domain.models import (
    LatLon,
    Place,
    RiskLevel,
    Route,
    RouteGeometry,
    RouteSection,
    RouteSource,
)

A = LatLon(41.8781, -87.6298)
B = LatLon(39.7392, -104.9903)


def _route(**overrides: object) -> Route:
    values: dict[str, object] = {
        "route_id": "route_1",
        "geometry": build_route_geometry([A, B], 1003.0),
        "distance_miles": 1003.0,
        "duration_seconds": 54_000.0,
        "source": RouteSource.PROVIDER,
    }
    values.update(overrides)
    return Route(**values)  # type: ignore[arg-type]


# --- LatLon ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("lat", "lon", "message"),
    [
        (90.1, 0.0, "latitude"),
        (-90.1, 0.0, "latitude"),
        (math.nan, 0.0, "latitude"),
        (0.0, 180.1, "longitude"),
        (0.0, math.inf, "longitude"),
    ],
)
def test_latlon_rejects_out_of_range_values(lat: float, lon: float, message: str) -> None:
    with pytest.raises(DomainError, match=message):
        LatLon(lat, lon)


def test_latlon_is_immutable() -> None:
    with pytest.raises(dataclasses.FrozenInstanceError):
        A.lat = 0.0  # type: ignore[misc]


# --- RouteGeometry ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("coordinates", "cumulative", "message"),
    [
        ((A,), (0.0,), "at least 2 points"),
        ((A, B), (0.0,), "one cumulative distance per point"),
        ((A, B), (1.0, 2.0), "start at 0"),
        ((A, B, A), (0.0, 5.0, 4.0), "never decrease"),
        ((A, A), (0.0, 0.0), "positive, finite length"),
    ],
)
def test_route_geometry_invariants(
    coordinates: tuple[LatLon, ...], cumulative: tuple[float, ...], message: str
) -> None:
    with pytest.raises(DomainError, match=message):
        RouteGeometry(coordinates=coordinates, cumulative_miles=cumulative)


# --- Route ------------------------------------------------------------------------------


def test_valid_route() -> None:
    route = _route(sections=(RouteSection(500.0, 27_000.0), RouteSection(503.0, 27_000.0)))
    assert route.geometry.total_miles == route.distance_miles == 1003.0
    assert route.source == "provider"


@pytest.mark.parametrize("distance", [0.0, -1.0, math.nan])
def test_route_rejects_non_positive_distance(distance: float) -> None:
    with pytest.raises(DomainError, match="distance_miles"):
        _route(distance_miles=distance)


@pytest.mark.parametrize("duration", [0.0, -60.0, math.inf])
def test_route_rejects_non_positive_duration(duration: float) -> None:
    with pytest.raises(DomainError, match="duration_seconds"):
        _route(duration_seconds=duration)


def test_route_rejects_geometry_not_scaled_to_provider_distance() -> None:
    with pytest.raises(DomainError, match="must equal the provider distance"):
        _route(distance_miles=1100.0)


def test_route_rejects_empty_id() -> None:
    with pytest.raises(DomainError, match="route_id"):
        _route(route_id="")


@pytest.mark.parametrize(("distance", "duration"), [(-1.0, 10.0), (1.0, -10.0), (math.nan, 1.0)])
def test_route_section_rejects_negative_values(distance: float, duration: float) -> None:
    with pytest.raises(DomainError, match="must be non-negative"):
        RouteSection(distance, duration)


def test_route_section_allows_zero_length() -> None:
    assert RouteSection(0.0, 0.0).duration_seconds == 0.0


# --- Place ------------------------------------------------------------------------------


def test_valid_place() -> None:
    place = Place("Springfield, MO", "MO", LatLon(37.2, -93.3))
    assert (place.label, place.state_code) == ("Springfield, MO", "MO")


@pytest.mark.parametrize(
    ("label", "state_code", "message"),
    [
        ("", "IL", "label"),
        ("   ", "IL", "label"),
        ("Chicago, IL", "il", "state_code"),
        ("Chicago, IL", "ILL", "state_code"),
        ("Chicago, IL", "I", "state_code"),
        ("Chicago, IL", "ÉÉ", "state_code"),
    ],
)
def test_place_rejects_invalid_values(label: str, state_code: str, message: str) -> None:
    with pytest.raises(DomainError, match=message):
        Place(label, state_code, A)


# --- RiskLevel --------------------------------------------------------------------------


def test_risk_levels_are_ordered_with_scores_zero_to_four() -> None:
    ordered = [
        RiskLevel.LOW,
        RiskLevel.MODERATE,
        RiskLevel.HIGH,
        RiskLevel.SEVERE,
        RiskLevel.NO_TRAVEL,
    ]
    assert sorted(RiskLevel) == ordered
    assert [level.score for level in ordered] == [0, 1, 2, 3, 4]
    assert max(RiskLevel.MODERATE, RiskLevel.SEVERE) is RiskLevel.SEVERE


def test_risk_level_labels_match_the_assessment() -> None:
    assert [level.label for level in RiskLevel] == [
        "Low",
        "Moderate",
        "High",
        "Severe",
        "No Travel",
    ]


def test_unknown_is_not_a_risk_level() -> None:
    assert "UNKNOWN" not in RiskLevel.__members__
