"""Tests for trips.domain.checkpoints (DEV-9)."""

import random
from decimal import Decimal

import pytest

from trips.domain.checkpoints import SUPPORTED_INTERVALS_MILES, place_checkpoints
from trips.domain.errors import DomainError
from trips.domain.geo import build_route_geometry
from trips.domain.models import Checkpoint, LatLon, Route, RouteSource

# East one degree along the equator, then north one degree: two legs of equal length.
L_SHAPE = [LatLon(0.0, 0.0), LatLon(0.0, 1.0), LatLon(1.0, 1.0)]


def _route(distance_miles: float, route_id: str = "route_1") -> Route:
    return Route(
        route_id=route_id,
        geometry=build_route_geometry(L_SHAPE, distance_miles),
        distance_miles=distance_miles,
        duration_seconds=distance_miles * 60.0,
        source=RouteSource.PROVIDER,
    )


def _distances(checkpoints: tuple[Checkpoint, ...]) -> list[Decimal]:
    return [c.distance_from_start_miles for c in checkpoints]


def _segments(checkpoints: tuple[Checkpoint, ...]) -> list[Decimal]:
    return [c.segment_miles for c in checkpoints]


# --- Placement and the midpoint rule ------------------------------------------------------


def test_v1_1_worked_example_60_miles_every_25() -> None:
    checkpoints = place_checkpoints(_route(60.0), 25)

    assert _distances(checkpoints) == [0, 25, 50, 60]
    assert _segments(checkpoints) == [Decimal("12.5"), 25, Decimal("17.5"), 5]
    assert sum(_segments(checkpoints)) == 60


def test_exact_multiple_has_no_duplicate_checkpoint_at_the_end() -> None:
    checkpoints = place_checkpoints(_route(100.0), 25)

    assert _distances(checkpoints) == [0, 25, 50, 75, 100]
    assert _segments(checkpoints) == [Decimal("12.5"), 25, 25, 25, Decimal("12.5")]


def test_route_shorter_than_the_interval_has_only_endpoints_covering_half_each() -> None:
    checkpoints = place_checkpoints(_route(8.0), 10)

    assert _distances(checkpoints) == [0, 8]
    assert _segments(checkpoints) == [4, 4]
    assert all(c.is_endpoint for c in checkpoints)


def test_route_exactly_one_interval_long() -> None:
    checkpoints = place_checkpoints(_route(10.0), 10)

    assert _distances(checkpoints) == [0, 10]
    assert _segments(checkpoints) == [5, 5]


def test_only_the_first_and_last_checkpoints_are_endpoints() -> None:
    checkpoints = place_checkpoints(_route(60.0), 25)
    assert [c.is_endpoint for c in checkpoints] == [True, False, False, True]


def test_ids_sequences_and_percentages() -> None:
    checkpoints = place_checkpoints(_route(60.0, route_id="route_2"), 25)

    assert [c.sequence for c in checkpoints] == [0, 1, 2, 3]
    # Matches the spec v1.0 §11 example: cp_001 is the first interval checkpoint.
    assert [c.checkpoint_id for c in checkpoints] == [
        "route_2_cp_000",
        "route_2_cp_001",
        "route_2_cp_002",
        "route_2_cp_003",
    ]
    assert [c.route_pct for c in checkpoints] == pytest.approx([0.0, 41.6667, 83.3333, 100.0])


@pytest.mark.parametrize("interval", SUPPORTED_INTERVALS_MILES)
def test_segments_always_add_up_to_the_route_distance_exactly(interval: int) -> None:
    """Property test: seeded random route lengths, from very short to coast to coast."""
    rng = random.Random(20261207 + interval)
    lengths = [rng.uniform(0.05, 3000.0) for _ in range(300)]
    lengths += [round(rng.uniform(1.0, 500.0), 1) for _ in range(100)]  # provider-like
    lengths += [float(interval * k) for k in range(1, 20)]  # exact multiples

    for length in lengths:
        checkpoints = place_checkpoints(_route(length), interval)
        total = Decimal(str(length))
        distances = _distances(checkpoints)

        assert sum(_segments(checkpoints)) == total, length
        assert all(segment > 0 for segment in _segments(checkpoints)), length
        assert distances[0] == 0 and distances[-1] == total, length
        assert all(a < b for a, b in zip(distances, distances[1:], strict=False)), length
        assert all(d - distances[i] == interval for i, d in enumerate(distances[1:-1])), length


def test_long_route_at_ten_miles_has_251_checkpoints() -> None:
    checkpoints = place_checkpoints(_route(2500.0), 10)
    assert len(checkpoints) == 251
    assert sum(_segments(checkpoints)) == 2500


# --- Positions on the road shape ------------------------------------------------------------


def test_checkpoints_lie_on_the_road_shape() -> None:
    # On the L-shaped route the corner is at half the distance: checkpoints before it
    # are on the equator leg (lat 0), checkpoints after it are on the meridian leg (lon 1).
    checkpoints = place_checkpoints(_route(130.0), 10)

    for checkpoint in checkpoints:
        position = checkpoint.position
        if checkpoint.distance_from_start_miles <= 65:
            assert position.lat == pytest.approx(0.0, abs=1e-9)
            assert 0.0 <= position.lon <= 1.0 + 1e-9
        else:
            assert position.lon == pytest.approx(1.0, abs=1e-9)
            assert 0.0 <= position.lat <= 1.0 + 1e-9

    assert (checkpoints[0].position.lat, checkpoints[0].position.lon) == (0.0, 0.0)
    assert (checkpoints[-1].position.lat, checkpoints[-1].position.lon) == (1.0, 1.0)


def test_checkpoints_are_spaced_by_road_distance() -> None:
    checkpoints = place_checkpoints(_route(130.0), 10)
    # 30 of 65 miles along the first (one-degree) leg is 30/65 of a degree east.
    at_30 = checkpoints[3]
    assert at_30.distance_from_start_miles == 30
    assert at_30.position.lon == pytest.approx(30 / 65, rel=1e-9)


# --- Validation ------------------------------------------------------------------------------


@pytest.mark.parametrize("interval", [0, 5, 15, 20, 100, -10])
def test_unsupported_interval_is_rejected(interval: int) -> None:
    with pytest.raises(DomainError, match="interval must be one of"):
        place_checkpoints(_route(60.0), interval)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"sequence": -1}, "sequence"),
        ({"checkpoint_id": ""}, "checkpoint_id"),
        ({"distance_from_start_miles": Decimal(-1)}, "distance"),
        ({"distance_from_start_miles": Decimal("NaN")}, "distance"),
        ({"segment_miles": Decimal("-0.1")}, "segment_miles"),
        ({"route_pct": 100.1}, "route_pct"),
    ],
)
def test_checkpoint_validation(overrides: dict[str, object], message: str) -> None:
    values: dict[str, object] = {
        "sequence": 0,
        "checkpoint_id": "route_1_cp_000",
        "distance_from_start_miles": Decimal(0),
        "route_pct": 0.0,
        "position": LatLon(0.0, 0.0),
        "segment_miles": Decimal("12.5"),
        "is_endpoint": True,
    }
    values.update(overrides)
    with pytest.raises(DomainError, match=message):
        Checkpoint(**values)  # type: ignore[arg-type]
