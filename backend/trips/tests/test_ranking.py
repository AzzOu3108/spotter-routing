"""Tests for trips.domain.ranking (DEV-12). Ranking cases follow spec v1.1 §D."""

from decimal import Decimal

import pytest

from trips.domain.checkpoints import place_checkpoints
from trips.domain.errors import DomainError
from trips.domain.geo import build_route_geometry
from trips.domain.models import LatLon, RiskLevel, Route, RouteSource
from trips.domain.ranking import (
    RiskSegment,
    RouteCandidate,
    rank_routes,
    summarize_route,
)

LOW, MODERATE, HIGH, SEVERE, NO_TRAVEL = (
    RiskLevel.LOW,
    RiskLevel.MODERATE,
    RiskLevel.HIGH,
    RiskLevel.SEVERE,
    RiskLevel.NO_TRAVEL,
)


def _segments(**miles_by_level: float) -> list[RiskSegment]:
    """Build segments from miles per level, e.g. _segments(low=90, severe=10)."""
    levels = {
        "low": LOW,
        "moderate": MODERATE,
        "high": HIGH,
        "severe": SEVERE,
        "no_travel": NO_TRAVEL,
        "unknown": None,
    }
    return [RiskSegment(Decimal(str(m)), levels[name]) for name, m in miles_by_level.items() if m]


def _route(label: str, duration_minutes: float, **miles_by_level: float) -> RouteCandidate:
    return RouteCandidate(
        route_id=label.lower().replace(" ", "_"),
        label=label,
        duration_seconds=duration_minutes * 60,
        summary=summarize_route(_segments(**miles_by_level)),
    )


def _labels(candidates: tuple[RouteCandidate, ...]) -> list[str]:
    return [c.label for c in candidates]


# --- Summaries --------------------------------------------------------------------------


def test_summary_adds_miles_per_level() -> None:
    summary = summarize_route(
        _segments(low=40, moderate=25, high=15, severe=10, no_travel=5, unknown=5)
    )
    assert summary.total_miles == 100
    assert (
        summary.low_miles,
        summary.moderate_miles,
        summary.high_miles,
        summary.severe_miles,
        summary.no_travel_miles,
        summary.unknown_miles,
    ) == (40, 25, 15, 10, 5, 5)
    # (0*40 + 1*25 + 2*15 + 3*10 + 4*5) / 95 known miles = 105 / 95 = 1.105... -> 1.1
    assert summary.average_risk_score == Decimal("1.1")
    assert summary.forecast_coverage_pct == Decimal("95.0")
    assert summary.has_no_travel
    assert not summary.incomplete


def test_average_excludes_unknown_miles_instead_of_counting_them_as_low() -> None:
    summary = summarize_route(_segments(severe=50, unknown=50))
    assert summary.average_risk_score == Decimal("3.0")  # not 1.5
    assert summary.incomplete


def test_rounding_is_half_up_not_bankers() -> None:
    # Python's round(0.25, 1) gives 0.2; the display and ranking use half-up: 0.3.
    summary = summarize_route(_segments(low=3, moderate=1))
    assert summary.average_risk_score == Decimal("0.3")
    assert summarize_route(_segments(low=Decimal("0.25"))).low_miles == Decimal("0.3")  # type: ignore[arg-type]


def test_all_unknown_route_has_no_average() -> None:
    summary = summarize_route(_segments(unknown=80))
    assert summary.average_risk_score is None
    assert summary.forecast_coverage_pct == Decimal("0.0")
    assert summary.incomplete


@pytest.mark.parametrize(
    ("unknown", "incomplete"), [(Decimal("10"), False), (Decimal("10.01"), True)]
)
def test_incomplete_means_more_than_ten_percent_unknown(unknown: Decimal, incomplete: bool) -> None:
    segments = [RiskSegment(Decimal(100) - unknown, LOW), RiskSegment(unknown, None)]
    assert summarize_route(segments).incomplete is incomplete


def test_summary_of_real_checkpoints_adds_up_to_the_route_distance() -> None:
    route = Route(
        route_id="route_1",
        geometry=build_route_geometry([LatLon(0, 0), LatLon(0, 1)], 60.0),
        distance_miles=60.0,
        duration_seconds=3600.0,
        source=RouteSource.PROVIDER,
    )
    checkpoints = place_checkpoints(route, 25)  # segments 12.5 / 25 / 17.5 / 5
    levels = [LOW, SEVERE, HIGH, None]
    summary = summarize_route(
        [RiskSegment(c.segment_miles, level) for c, level in zip(checkpoints, levels, strict=True)]
    )
    assert (summary.low_miles, summary.severe_miles, summary.high_miles) == (
        Decimal("12.5"),
        Decimal("25.0"),
        Decimal("17.5"),
    )
    assert summary.unknown_miles == Decimal("5.0")
    assert summary.total_miles == Decimal("60.0")


@pytest.mark.parametrize(
    "segments",
    [
        [],
        [RiskSegment(Decimal(-1), LOW)],
        [RiskSegment(Decimal("NaN"), LOW)],
        [RiskSegment(Decimal(0), LOW)],
    ],
)
def test_invalid_segments_are_rejected(segments: list[RiskSegment]) -> None:
    with pytest.raises(DomainError):
        summarize_route(segments)


# --- Ranking (spec v1.1 §D: each priority wins although the lower ones are worse) ------


def test_fewer_severe_miles_wins_despite_everything_else() -> None:
    safer = _route("Route 2", 300, severe=0, high=50, low=50)  # avg 1.0, slower
    faster = _route("Route 1", 200, severe=10, low=90)  # avg 0.3, faster, no High
    ranking = rank_routes([faster, safer])

    assert ranking.recommended is safer
    assert ranking.reason == "Route 2: 0.0 severe miles vs 10.0 on Route 1"


def test_fewer_high_miles_wins_when_severe_is_equal() -> None:
    better = _route("Route 1", 300, high=10, moderate=90)  # avg 1.1, slower
    worse = _route("Route 2", 200, high=20, low=80)  # avg 0.4, faster
    ranking = rank_routes([worse, better])

    assert ranking.recommended is better
    assert ranking.reason == "Route 1: 10.0 high-risk miles vs 20.0 on Route 2"


def test_lower_average_risk_wins_despite_a_longer_time() -> None:
    calmer = _route("Route 3", 300, moderate=50, low=50)  # avg 0.5
    quicker = _route("Route 1", 200, moderate=80, low=20)  # avg 0.8
    ranking = rank_routes([quicker, calmer])

    assert ranking.recommended is calmer
    assert ranking.reason == "Route 3: average risk 0.5 vs 0.8 on Route 1"


def test_rounding_tie_lets_travel_time_decide() -> None:
    # Raw averages 1.04 and 1.00 both display as 1.0, so the faster route wins even
    # though its raw average is slightly higher.
    slightly_riskier_but_faster = _route("Route 1", 200, high=10, moderate=84, low=6)
    slower = _route("Route 2", 238, high=10, moderate=80, low=10)
    ranking = rank_routes([slower, slightly_riskier_but_faster])

    assert slightly_riskier_but_faster.summary.average_risk_score == Decimal("1.0")
    assert slower.summary.average_risk_score == Decimal("1.0")
    assert ranking.recommended is slightly_riskier_but_faster
    assert ranking.reason == "Equal risk; Route 1 is 38 min faster"


def test_no_travel_miles_outrank_severe_miles() -> None:
    severe_only = _route("Route 1", 300, severe=50, low=50)
    with_no_travel = _route("Route 2", 200, no_travel=5, low=95)
    ranking = rank_routes([with_no_travel, severe_only])

    assert ranking.recommended is severe_only
    assert ranking.reason == "Route 1: 0.0 No Travel miles vs 5.0 on Route 2"


def test_exact_tie_falls_back_to_provider_order_and_is_stable() -> None:
    routes = [_route(f"Route {n}", 200, low=100) for n in (1, 2, 3)]
    first = rank_routes(routes)
    again = rank_routes(routes)

    assert _labels(first.ordered) == ["Route 1", "Route 2", "Route 3"]
    assert first.ordered == again.ordered
    assert (
        first.reason == "Equal risk and travel time; Route 1 is the routing provider's first choice"
    )


def test_full_order_of_three_routes() -> None:
    a = _route("Route 1", 200, severe=5, low=95)
    b = _route("Route 2", 300, low=100)
    c = _route("Route 3", 250, high=5, low=95)
    assert _labels(rank_routes([a, b, c]).ordered) == ["Route 2", "Route 3", "Route 1"]


def test_identical_routes_are_both_kept() -> None:
    twin = _route("Route 1", 200, low=100)
    ranking = rank_routes([twin, twin])
    assert len(ranking.ordered) == 2 and ranking.recommended is twin


# --- Missing weather ---------------------------------------------------------------------


def test_caveat_when_the_recommended_route_is_incomplete() -> None:
    incomplete = _route("Route 1", 200, low=82, unknown=18)
    complete = _route("Route 2", 300, high=30, low=70)
    ranking = rank_routes([incomplete, complete])

    assert ranking.recommended is incomplete  # not demoted (approved 2026-12-07)
    assert ranking.reason == (
        "Route 1: 0.0 high-risk miles vs 30.0 on Route 2; note 18% of this route has no forecast"
    )


def test_no_caveat_when_only_the_runner_up_is_incomplete() -> None:
    complete = _route("Route 1", 200, low=100)
    incomplete = _route("Route 2", 300, high=30, low=50, unknown=20)
    assert "no forecast" not in rank_routes([complete, incomplete]).reason


def test_route_without_any_forecast_sorts_after_known_averages() -> None:
    unknown = _route("Route 1", 100, unknown=100)
    known = _route("Route 2", 300, moderate=100)  # avg 1.0, much slower
    ranking = rank_routes([unknown, known])

    assert ranking.recommended is known
    assert ranking.reason == "Route 2: average risk 1.0; Route 1 has no forecast data"


# --- Single route, errors and duration wording ------------------------------------------


def test_single_route() -> None:
    only = _route("Route 1", 200, low=100)
    ranking = rank_routes([only])
    assert ranking.recommended is only
    assert ranking.reason == "Only one route available"


def test_single_incomplete_route_still_gets_the_caveat() -> None:
    ranking = rank_routes([_route("Route 1", 200, unknown=100)])
    assert ranking.reason == "Only one route available; note 100% of this route has no forecast"


def test_no_routes_is_an_error() -> None:
    with pytest.raises(DomainError, match="at least one route"):
        rank_routes([])


@pytest.mark.parametrize(
    ("faster_by_minutes", "wording"),
    [
        (0.3, "under a minute"),
        (38, "38 min"),
        (65, "1 h 5 min"),
        (120, "2 h"),
        (89.5, "1 h 30 min"),
    ],
)
def test_time_difference_wording(faster_by_minutes: float, wording: str) -> None:
    fast = _route("Route 1", 200, low=100)
    slow = _route("Route 2", 200 + faster_by_minutes, low=100)
    assert rank_routes([slow, fast]).reason == f"Equal risk; Route 1 is {wording} faster"
