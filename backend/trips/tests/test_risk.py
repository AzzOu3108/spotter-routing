"""Tests for trips.domain.risk (DEV-11). Boundary cases are from spec v1.0 §12."""

import math
from decimal import Decimal

import pytest

from trips.domain import risk
from trips.domain.errors import DomainError
from trips.domain.models import RiskLevel, WeatherSample
from trips.domain.risk import (
    RiskAssessment,
    apply_load_rules,
    assess_weather,
    classify_rain,
    classify_snow,
    classify_wind,
    risk_label,
)

LOW, MODERATE, HIGH, SEVERE, NO_TRAVEL = (
    RiskLevel.LOW,
    RiskLevel.MODERATE,
    RiskLevel.HIGH,
    RiskLevel.SEVERE,
    RiskLevel.NO_TRAVEL,
)
LIGHT_LOAD_LB = 10_000.0


def _sample(
    wind: float | None = 5.0,
    rain: float | None = 0.0,
    showers: float | None = 0.0,
    snow: float | None = 0.0,
) -> WeatherSample:
    return WeatherSample(
        wind_speed_mph=wind,
        rain_in_per_hr=rain,
        showers_in_per_hr=showers,
        snowfall_in_per_hr=snow,
    )


# --- Thresholds (ASSESSMENT REQUIREMENT, v1.0 §12 boundary list) -------------------------


@pytest.mark.parametrize(
    ("wind_mph", "expected"),
    [
        ("0", LOW),
        ("24.99", LOW),
        ("25", MODERATE),
        ("34.6", MODERATE),
        ("34.9", MODERATE),
        ("35", HIGH),
        ("44.99", HIGH),
        ("45", SEVERE),
        ("54.9", SEVERE),
        ("55", NO_TRAVEL),
        ("80", NO_TRAVEL),
    ],
)
def test_wind_thresholds(wind_mph: str, expected: RiskLevel) -> None:
    assert classify_wind(Decimal(wind_mph)) is expected


@pytest.mark.parametrize(
    ("rain_in", "expected"),
    [
        ("0", LOW),
        ("0.099", LOW),
        ("0.10", MODERATE),
        ("0.249", MODERATE),
        ("0.25", HIGH),
        ("0.499", HIGH),
        ("0.50", SEVERE),
        ("1.00", SEVERE),
        ("1.001", NO_TRAVEL),
        ("1.01", NO_TRAVEL),
    ],
)
def test_rain_thresholds(rain_in: str, expected: RiskLevel) -> None:
    assert classify_rain(Decimal(rain_in)) is expected


@pytest.mark.parametrize(
    ("snow_in", "expected"),
    [
        ("0", LOW),
        ("0.499", LOW),
        ("0.5", MODERATE),
        ("0.99", MODERATE),
        ("1.0", HIGH),
        ("1.99", HIGH),
        ("2.0", SEVERE),
        ("3.0", SEVERE),
        ("3.001", NO_TRAVEL),
        ("3.01", NO_TRAVEL),
    ],
)
def test_snow_thresholds(snow_in: str, expected: RiskLevel) -> None:
    assert classify_snow(Decimal(snow_in)) is expected


# --- Load rules (ASSESSMENT REQUIREMENT) ----------------------------------------------------


@pytest.mark.parametrize(
    ("wind_mph", "load_lb", "expected"),
    [
        # 45-54 mph: >30,000 lb is No Travel; exactly 30,000 is not ">".
        ("45", 30_000, SEVERE),
        ("45", 30_001, NO_TRAVEL),
        ("54.9", 30_001, NO_TRAVEL),
        ("54.9", 30_000, SEVERE),
        # 35-44 mph: >40,000 lb is Severe; exactly 40,000 is not ">".
        ("35", 40_000, HIGH),
        ("35", 40_001, SEVERE),
        ("44.9", 40_001, SEVERE),
        # 45-54 mph with 30,001-40,000 lb is still No Travel (the first rule applies).
        ("50", 35_000, NO_TRAVEL),
        # 55 mph and above: No Travel for any load.
        ("55", 1, NO_TRAVEL),
        ("55", 80_000, NO_TRAVEL),
        # Below 35 mph no load rule applies, however heavy the truck.
        ("34.9", 80_000, MODERATE),
        ("10", 80_000, LOW),
    ],
)
def test_load_rules(wind_mph: str, load_lb: int, expected: RiskLevel) -> None:
    wind = Decimal(wind_mph)
    assert apply_load_rules(classify_wind(wind), wind, load_lb) is expected


def test_load_rules_only_raise_the_level() -> None:
    assert apply_load_rules(NO_TRAVEL, Decimal("40"), 40_001) is NO_TRAVEL


@pytest.mark.parametrize("load_lb", [0, -1, math.nan, math.inf])
def test_invalid_load_weight_is_rejected(load_lb: float) -> None:
    with pytest.raises(DomainError, match="load weight"):
        apply_load_rules(LOW, Decimal("10"), load_lb)
    with pytest.raises(DomainError, match="load weight"):
        assess_weather(_sample(), load_lb)


# --- Combination (IMPLEMENTATION DECISION, v1.0 §8) ---------------------------------------


def test_worst_of_wind_moderate_and_snow_severe_is_severe() -> None:
    result = assess_weather(_sample(wind=30.0, snow=2.5), LIGHT_LOAD_LB)
    assert (result.wind, result.rain, result.snow) == (MODERATE, LOW, SEVERE)
    assert result.overall is SEVERE


def test_calm_weather_is_low() -> None:
    assert assess_weather(_sample(), LIGHT_LOAD_LB).overall is LOW


def test_load_rule_is_applied_inside_assessment() -> None:
    heavy = assess_weather(_sample(wind=46.0), 30_001)
    light = assess_weather(_sample(wind=46.0), 30_000)
    assert heavy.wind is NO_TRAVEL and heavy.overall is NO_TRAVEL
    assert light.wind is SEVERE and light.overall is SEVERE


def test_rain_includes_showers() -> None:
    result = assess_weather(_sample(rain=0.2, showers=0.1), LIGHT_LOAD_LB)
    assert result.rain is HIGH  # 0.30 in/hr, although neither part alone is High


def test_rain_sum_is_exact_at_a_boundary() -> None:
    # In float, 0.01 + 0.09 == 0.09999999999999999, which would wrongly be Low.
    assert 0.01 + 0.09 < 0.10
    assert assess_weather(_sample(rain=0.01, showers=0.09), LIGHT_LOAD_LB).rain is MODERATE


@pytest.mark.parametrize(
    "sample",
    [
        _sample(wind=None, rain=0.3),  # missing wind with rain present (v1.0 §12)
        _sample(rain=None),
        _sample(showers=None),
        _sample(snow=None),
        _sample(wind=math.nan),
        _sample(snow=math.inf),
        _sample(rain=-0.01),  # negative values are invalid provider data
        _sample(wind=-1.0),
    ],
)
def test_missing_or_invalid_weather_is_unknown_never_low(sample: WeatherSample) -> None:
    assert assess_weather(sample, LIGHT_LOAD_LB).overall is None


def test_unknown_variable_hides_nothing_else() -> None:
    result = assess_weather(_sample(wind=None, snow=2.5), LIGHT_LOAD_LB)
    assert (result.wind, result.snow, result.overall) == (None, SEVERE, None)


def test_known_no_travel_wins_over_unknown_variables() -> None:
    # Nothing can be worse than No Travel, so an unknown variable cannot change it.
    assert RiskAssessment(wind=NO_TRAVEL, rain=None, snow=LOW).overall is NO_TRAVEL
    assert RiskAssessment(wind=None, rain=None, snow=NO_TRAVEL).overall is NO_TRAVEL
    heavy_truck = assess_weather(_sample(wind=50.0, rain=None), 30_001)
    assert heavy_truck.overall is NO_TRAVEL


def test_known_severe_with_an_unknown_variable_stays_unknown() -> None:
    # Below No Travel the unknown variable could still be worse, so the spec's rule holds.
    assert RiskAssessment(wind=SEVERE, rain=None, snow=LOW).overall is None


# --- Labels and documentation ---------------------------------------------------------------


def test_labels() -> None:
    assert risk_label(None) == "Unknown"
    assert risk_label(NO_TRAVEL) == "No Travel"


@pytest.mark.parametrize(
    "rule",
    [
        classify_wind,
        classify_rain,
        classify_snow,
        apply_load_rules,
        assess_weather,
        RiskAssessment.overall,
    ],
)
def test_every_rule_cites_its_source(rule: object) -> None:
    doc = getattr(rule, "__doc__", "") or ""
    assert "ASSESSMENT REQUIREMENT" in doc or "IMPLEMENTATION DECISION" in doc


def test_module_documents_exact_comparisons() -> None:
    assert "IMPLEMENTATION DECISION (exact comparisons)" in (risk.__doc__ or "")
