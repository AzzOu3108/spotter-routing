"""Route risk summaries, the route ranking and the recommendation reason.

ASSESSMENT REQUIREMENT: recommend the route with (1) the fewest Severe miles,
(2) the fewest High miles, (3) the lowest average risk, (4) the shortest travel time.

IMPLEMENTATION DECISION (spec v1.1 §D): metrics are compared at the precision shown
to the user (miles and average risk rounded half-up to 0.1), so a tie on screen is a
tie in the ranking and travel time can decide. The summary exposes exactly those
rounded values, so the screen and the ranking always agree.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from trips.domain.errors import DomainError
from trips.domain.models import RiskLevel

# Routes with more than this share of unknown miles are flagged incomplete (v1.1 §E).
INCOMPLETE_UNKNOWN_SHARE = Decimal("0.10")

_TENTH = Decimal("0.1")
_ONE = Decimal("1")
_HUNDRED = Decimal(100)


@dataclass(frozen=True, slots=True)
class RiskSegment:
    """The road a checkpoint represents and its overall risk (``None`` = unknown)."""

    segment_miles: Decimal
    level: RiskLevel | None


@dataclass(frozen=True, slots=True)
class RouteSummary:
    """Risk totals for one route. Miles and averages are rounded half-up to 0.1."""

    total_miles: Decimal
    no_travel_miles: Decimal
    severe_miles: Decimal
    high_miles: Decimal
    moderate_miles: Decimal
    low_miles: Decimal
    unknown_miles: Decimal
    average_risk_score: Decimal | None
    forecast_coverage_pct: Decimal
    incomplete: bool
    has_no_travel: bool


@dataclass(frozen=True, slots=True)
class RouteCandidate:
    """A route to rank. Its position in the input is the provider's order."""

    route_id: str
    label: str
    duration_seconds: float
    summary: RouteSummary


@dataclass(frozen=True, slots=True)
class Ranking:
    ordered: tuple[RouteCandidate, ...]
    reason: str

    @property
    def recommended(self) -> RouteCandidate:
        return self.ordered[0]


def summarize_route(segments: Sequence[RiskSegment]) -> RouteSummary:
    """Add up the miles at each risk level along a route.

    IMPLEMENTATION DECISION (spec v1.0 §9, v1.1 §E): the average risk score is the
    distance-weighted mean of the scores (Low 0 ... No Travel 4) over checkpoints
    with known weather; unknown miles are reported separately, excluded from the
    average, and make the route ``incomplete`` above 10% of its length. Missing
    weather never counts as Low.
    """
    if not segments:
        raise DomainError("a route summary needs at least one checkpoint segment")
    if any(not s.segment_miles.is_finite() or s.segment_miles < 0 for s in segments):
        raise DomainError("checkpoint segment miles must be finite and >= 0")

    miles_by_level = {level: Decimal(0) for level in RiskLevel}
    unknown = Decimal(0)
    for segment in segments:
        if segment.level is None:
            unknown += segment.segment_miles
        else:
            miles_by_level[segment.level] += segment.segment_miles

    total = sum(miles_by_level.values(), unknown)
    if total <= 0:
        raise DomainError("a route summary needs a positive total distance")
    known = total - unknown
    weighted_score = sum(level.score * miles for level, miles in miles_by_level.items())

    return RouteSummary(
        total_miles=_tenth(total),
        no_travel_miles=_tenth(miles_by_level[RiskLevel.NO_TRAVEL]),
        severe_miles=_tenth(miles_by_level[RiskLevel.SEVERE]),
        high_miles=_tenth(miles_by_level[RiskLevel.HIGH]),
        moderate_miles=_tenth(miles_by_level[RiskLevel.MODERATE]),
        low_miles=_tenth(miles_by_level[RiskLevel.LOW]),
        unknown_miles=_tenth(unknown),
        average_risk_score=_tenth(weighted_score / known) if known > 0 else None,
        forecast_coverage_pct=_tenth(known / total * _HUNDRED),
        incomplete=unknown > total * INCOMPLETE_UNKNOWN_SHARE,
        has_no_travel=miles_by_level[RiskLevel.NO_TRAVEL] > 0,
    )


def rank_routes(candidates: Sequence[RouteCandidate]) -> Ranking:
    """Order routes best first and explain why the first one is recommended.

    ASSESSMENT REQUIREMENT: fewest Severe miles, then fewest High miles, then lowest
    average risk, then shortest travel time, compared strictly in that order (never
    a weighted sum).

    IMPLEMENTATION DECISION (spec v1.0 §8): No Travel miles are compared first, as a
    safety-first criterion the assessment's list omits. Routes with no known weather
    at all sort after routes with a known average. The provider's order breaks any
    remaining tie, so the result is deterministic.

    IMPLEMENTATION DECISION (approved 2026-12-07): routes with missing weather are
    not demoted; if the recommended route is incomplete the reason says so.
    """
    if not candidates:
        raise DomainError("at least one route is needed for a recommendation")
    by_rank = sorted(enumerate(candidates), key=lambda pair: (*_risk_key(pair[1]), pair[0]))
    ordered = tuple(candidate for _, candidate in by_rank)

    best = ordered[0]
    reason = "Only one route available" if len(ordered) == 1 else _reason(best, ordered[1])
    if best.summary.incomplete:
        missing_pct = (_HUNDRED - best.summary.forecast_coverage_pct).quantize(
            _ONE, rounding=ROUND_HALF_UP
        )
        reason += f"; note {missing_pct}% of this route has no forecast"
    return Ranking(ordered=ordered, reason=reason)


def _risk_key(candidate: RouteCandidate) -> tuple[Decimal, Decimal, Decimal, bool, Decimal, float]:
    summary = candidate.summary
    average = summary.average_risk_score
    return (
        summary.no_travel_miles,
        summary.severe_miles,
        summary.high_miles,
        average is None,  # unknown average sorts last
        average if average is not None else Decimal(0),
        candidate.duration_seconds,
    )


def _reason(best: RouteCandidate, runner_up: RouteCandidate) -> str:
    """Explain the first ranking criterion on which ``best`` beats ``runner_up``."""
    a, b = best.summary, runner_up.summary
    for name, best_value, other_value in (
        ("No Travel miles", a.no_travel_miles, b.no_travel_miles),
        ("severe miles", a.severe_miles, b.severe_miles),
        ("high-risk miles", a.high_miles, b.high_miles),
    ):
        if best_value != other_value:
            return f"{best.label}: {best_value} {name} vs {other_value} on {runner_up.label}"

    if a.average_risk_score != b.average_risk_score:
        if b.average_risk_score is None:
            return (
                f"{best.label}: average risk {a.average_risk_score}; "
                f"{runner_up.label} has no forecast data"
            )
        return (
            f"{best.label}: average risk {a.average_risk_score} "
            f"vs {b.average_risk_score} on {runner_up.label}"
        )

    if best.duration_seconds != runner_up.duration_seconds:
        faster = _format_duration(runner_up.duration_seconds - best.duration_seconds)
        return f"Equal risk; {best.label} is {faster} faster"
    return f"Equal risk and travel time; {best.label} is the routing provider's first choice"


def _format_duration(seconds: float) -> str:
    minutes = int(Decimal(seconds / 60).quantize(_ONE, rounding=ROUND_HALF_UP))
    if minutes == 0:
        return "under a minute"
    hours, minutes = divmod(minutes, 60)
    if hours == 0:
        return f"{minutes} min"
    return f"{hours} h {minutes} min" if minutes else f"{hours} h"


def _tenth(value: Decimal) -> Decimal:
    """Round half-up to 0.1, as displayed (Python's round() would round 0.25 to 0.2)."""
    return value.quantize(_TENTH, rounding=ROUND_HALF_UP)
