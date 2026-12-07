"""Tests for display-line simplification (trips.domain.simplify, DEV-20)."""

import math
import random

import pytest

from trips.domain.errors import DomainError
from trips.domain.models import LatLon
from trips.domain.simplify import DEFAULT_MAX_POINTS, simplify_line


def _is_ordered_subset(part: tuple[LatLon, ...], whole: list[LatLon]) -> bool:
    remaining = iter(whole)
    return all(any(p == q for q in remaining) for p in part)


def test_a_line_within_the_budget_is_returned_unchanged() -> None:
    line = [LatLon(40.0, -100.0 + i * 0.01) for i in range(DEFAULT_MAX_POINTS)]
    assert simplify_line(line) == tuple(line)


def test_a_straight_line_keeps_only_its_ends() -> None:
    line = [LatLon(40.0 + i * 0.001, -100.0 + i * 0.002) for i in range(5000)]
    assert simplify_line(line, max_points=100) == (line[0], line[-1])


def test_corners_are_kept_and_points_on_straight_stretches_dropped() -> None:
    # An L-shape: 0.5° east, then 0.5° north, with points every 0.001°.
    east = [LatLon(40.0, -100.0 + i * 0.001) for i in range(501)]
    north = [LatLon(40.0 + i * 0.001, -99.5) for i in range(1, 501)]
    line = east + north

    assert simplify_line(line, max_points=10) == (line[0], LatLon(40.0, -99.5), line[-1])


def test_a_wiggly_line_fits_the_budget_with_its_ends_and_order() -> None:
    rng = random.Random(20)
    line = [LatLon(39.0, -105.0)]
    for _ in range(20_000):
        last = line[-1]
        line.append(LatLon(last.lat + rng.uniform(-0.01, 0.01), last.lon + rng.uniform(0, 0.01)))

    simplified = simplify_line(line)

    assert 2 <= len(simplified) <= DEFAULT_MAX_POINTS
    assert simplified[0] == line[0] and simplified[-1] == line[-1]
    assert _is_ordered_subset(simplified, line)


def test_small_wiggles_under_five_metres_are_removed() -> None:
    # Zig-zag of +-0.00002° (about 2 m) around a straight line.
    line = [LatLon(40.0 + (0.00002 if i % 2 else 0.0), -100.0 + i * 0.001) for i in range(3000)]
    assert simplify_line(line, max_points=2999) == (line[0], line[-1])


def test_a_closed_loop_keeps_its_far_side() -> None:
    # Start and end coincide, so distances are measured to a point, not a segment.
    angles = [2 * math.pi * i / 400 for i in range(401)]
    loop = [LatLon(40.0 + 0.5 * math.sin(a), -100.0 + 0.5 * math.cos(a)) for a in angles]
    simplified = simplify_line(loop, max_points=50)

    assert len(simplified) <= 50
    assert min(p.lon for p in simplified) == pytest.approx(-100.5, abs=0.01)


def test_a_detour_of_about_ten_metres_is_kept_when_the_budget_allows() -> None:
    line = [LatLon(40.0, -100.0 + i * 0.001) for i in range(2000)]
    line[1000] = LatLon(40.0001, line[1000].lon)  # about 11 m off the road

    simplified = simplify_line(line, max_points=1999)

    assert line[1000] in simplified
    assert len(simplified) <= 5  # the spike and its two feet, plus the ends


def test_a_backtrack_along_the_same_road_is_kept() -> None:
    # The truck goes 0.5° west, turns back and drives 1.5° east. The turning point
    # lies on the start-end line but beyond its start, so the distance must be
    # measured to the segment, not to the infinite line.
    west = [LatLon(40.0, -100.0 - i * 0.001) for i in range(501)]
    east = [LatLon(40.0, -100.5 + i * 0.001) for i in range(1, 1501)]
    line = west + east

    assert simplify_line(line, max_points=10) == (line[0], LatLon(40.0, -100.5), line[-1])


@pytest.mark.parametrize("max_points", [1, 0, -3])
def test_a_budget_below_two_points_is_refused(max_points: int) -> None:
    with pytest.raises(DomainError, match="at least 2"):
        simplify_line([LatLon(0, 0), LatLon(1, 1), LatLon(2, 0)], max_points=max_points)
