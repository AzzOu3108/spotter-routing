"""Weather risk classification: the assessment's thresholds and load rules.

Every rule cites where it comes from. ASSESSMENT REQUIREMENT means it is transcribed
from Spotter's assessment; IMPLEMENTATION DECISION means the assessment leaves it
open and this is the documented choice (spec v1.0 §7-§8, v1.1 §F).

IMPLEMENTATION DECISION (exact comparisons): values are compared exactly against
the thresholds, without rounding (spec v1.0 §7 "implement exact boundary
comparisons"). They are converted with ``Decimal(str(value))``, which keeps the
provider's published decimal value, so float noise cannot move a value across a
boundary (in float, 0.01 + 0.09 rain + showers is 0.0999..., which would be Low).
"""

import math
from dataclasses import dataclass
from decimal import Decimal

from trips.domain.errors import DomainError
from trips.domain.models import RiskLevel, WeatherSample

UNKNOWN_LABEL = "Unknown"

# Load-rule weight limits, in pounds. ASSESSMENT REQUIREMENT.
NO_TRAVEL_LOAD_ABOVE_LB = 30_000
SEVERE_LOAD_ABOVE_LB = 40_000


@dataclass(frozen=True, slots=True)
class RiskAssessment:
    """Risk at one place and time: each weather variable and the combined level.

    ``None`` means the variable is unknown (missing or invalid forecast value).
    ``wind`` already includes the load rules.
    """

    wind: RiskLevel | None
    rain: RiskLevel | None
    snow: RiskLevel | None

    @property
    def overall(self) -> RiskLevel | None:
        """Worst of wind, rain and snow; ``None`` (Unknown) if any is unknown.

        IMPLEMENTATION DECISION (spec v1.0 §8): the assessment does not say how the
        three combine, so the checkpoint takes the most severe one. Missing weather
        is never treated as Low: one unknown variable makes the whole place Unknown,
        because the unknown one could be the dangerous one.

        IMPLEMENTATION DECISION (safety-first): if a known variable is already
        No Travel, the place is No Travel even when another variable is unknown,
        since nothing can be worse. Reporting it as Unknown would drop known
        No Travel miles from the route comparison.
        """
        known = [level for level in (self.wind, self.rain, self.snow) if level is not None]
        if RiskLevel.NO_TRAVEL in known:
            return RiskLevel.NO_TRAVEL
        if len(known) < 3:
            return None
        return max(known)


def classify_wind(wind_mph: Decimal) -> RiskLevel:
    """Wind risk from sustained wind speed, before load rules.

    ASSESSMENT REQUIREMENT: <25 Low, 25-34 Moderate, 35-44 High, 45-54 Severe,
    55 mph and above No Travel.

    IMPLEMENTATION DECISION: the assessment writes whole-number ranges, so each
    band runs up to the next band's lower bound: 34.9 mph is Moderate, 35 is High.
    """
    if wind_mph >= 55:
        return RiskLevel.NO_TRAVEL
    if wind_mph >= 45:
        return RiskLevel.SEVERE
    if wind_mph >= 35:
        return RiskLevel.HIGH
    if wind_mph >= 25:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def classify_rain(rain_in_per_hr: Decimal) -> RiskLevel:
    """Rain risk from rain intensity.

    ASSESSMENT REQUIREMENT: <0.10 Low, 0.10-0.25 Moderate, 0.25-0.50 High,
    0.50-1.00 Severe, >1.00 No Travel.

    IMPLEMENTATION DECISION: shared boundaries belong to the higher band (0.25 is
    High, 0.50 is Severe), except 1.00, which stays Severe because the assessment
    writes ">1.00" for No Travel (spec v1.0 §7).
    """
    if rain_in_per_hr > Decimal("1.00"):
        return RiskLevel.NO_TRAVEL
    if rain_in_per_hr >= Decimal("0.50"):
        return RiskLevel.SEVERE
    if rain_in_per_hr >= Decimal("0.25"):
        return RiskLevel.HIGH
    if rain_in_per_hr >= Decimal("0.10"):
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def classify_snow(snow_in_per_hr: Decimal) -> RiskLevel:
    """Snow risk from snowfall intensity.

    ASSESSMENT REQUIREMENT: <0.5 Low, 0.5-1.0 Moderate, 1.0-2.0 High,
    2.0-3.0 Severe, >3.0 No Travel.

    IMPLEMENTATION DECISION: shared boundaries belong to the higher band (1.0 is
    High, 2.0 is Severe), except 3.0, which stays Severe because the assessment
    writes ">3.0" for No Travel (spec v1.0 §7).
    """
    if snow_in_per_hr > Decimal("3.0"):
        return RiskLevel.NO_TRAVEL
    if snow_in_per_hr >= Decimal("2.0"):
        return RiskLevel.SEVERE
    if snow_in_per_hr >= Decimal("1.0"):
        return RiskLevel.HIGH
    if snow_in_per_hr >= Decimal("0.5"):
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def apply_load_rules(wind_level: RiskLevel, wind_mph: Decimal, load_weight_lb: float) -> RiskLevel:
    """Raise the wind risk for heavy loads in strong wind.

    ASSESSMENT REQUIREMENT:
    - 55 mph and above: No Travel for any load (already the wind level).
    - 45-54 mph and load >30,000 lb: No Travel.
    - 35-44 mph and load >40,000 lb: Severe.

    IMPLEMENTATION DECISION: the wind bands are the same as in ``classify_wind``
    ([45, 55) and [35, 45)), and ">" is strict: exactly 30,000 lb or 40,000 lb does
    not trigger the rule (spec v1.0 §7). The rules only ever raise the level.
    """
    _require_valid_load(load_weight_lb)
    if 45 <= wind_mph < 55 and load_weight_lb > NO_TRAVEL_LOAD_ABOVE_LB:
        return max(wind_level, RiskLevel.NO_TRAVEL)
    if 35 <= wind_mph < 45 and load_weight_lb > SEVERE_LOAD_ABOVE_LB:
        return max(wind_level, RiskLevel.SEVERE)
    return wind_level


def assess_weather(sample: WeatherSample, load_weight_lb: float) -> RiskAssessment:
    """Classify a forecast sample for a truck with the given load.

    Used for both route checkpoints and weather-corridor cells (spec v1.1 §B).

    IMPLEMENTATION DECISION (spec v1.1 §F): rain intensity is Open-Meteo's
    ``rain + showers`` (both are liquid precipitation, reported separately); if
    either is missing, rain is unknown. A missing, negative or non-finite value is
    unknown, never Low.
    """
    _require_valid_load(load_weight_lb)

    wind_mph = _measurement(sample.wind_speed_mph)
    wind = (
        None
        if wind_mph is None
        else apply_load_rules(classify_wind(wind_mph), wind_mph, load_weight_lb)
    )

    rain_in = _measurement(sample.rain_in_per_hr)
    showers_in = _measurement(sample.showers_in_per_hr)
    rain = None if rain_in is None or showers_in is None else classify_rain(rain_in + showers_in)

    snowfall_in = _measurement(sample.snowfall_in_per_hr)
    snow = None if snowfall_in is None else classify_snow(snowfall_in)

    return RiskAssessment(wind=wind, rain=rain, snow=snow)


def risk_label(level: RiskLevel | None) -> str:
    """Display label for a risk level, with ``None`` shown as "Unknown"."""
    return UNKNOWN_LABEL if level is None else level.label


def _measurement(value: float | None) -> Decimal | None:
    """Exact decimal form of a forecast value, or ``None`` if it is unusable."""
    if value is None or not math.isfinite(value) or value < 0:
        return None
    return Decimal(str(value))


def _require_valid_load(load_weight_lb: float) -> None:
    # The API rejects these first; the domain still refuses to classify nonsense.
    if not (math.isfinite(load_weight_lb) and load_weight_lb > 0):
        raise DomainError(f"load weight must be a positive number of pounds, got {load_weight_lb}")
