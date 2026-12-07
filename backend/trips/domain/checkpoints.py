"""Weather checkpoints along a route and the miles each one represents."""

from decimal import Decimal
from itertools import pairwise

from trips.domain.errors import DomainError
from trips.domain.geo import point_at_distance
from trips.domain.models import Checkpoint, Route

# ASSESSMENT REQUIREMENT: "Sample weather every 10 / 25 / 50 miles".
SUPPORTED_INTERVALS_MILES = (10, 25, 50)


def place_checkpoints(route: Route, interval_miles: int) -> tuple[Checkpoint, ...]:
    """Checkpoints every ``interval_miles`` along the road, plus the start and end.

    ASSESSMENT REQUIREMENT: sample weather every 10, 25 or 50 miles.

    Spec v1.0 §5: regular checkpoints sit at k x interval for every k with
    k x interval < route distance; the start (0) and end (route distance) are always
    included and marked as endpoints, so a distance that is an exact multiple of the
    interval gets no duplicate checkpoint at the end.

    IMPLEMENTATION DECISION (spec v1.1 §E, midpoint rule): each checkpoint
    represents the road from halfway to the previous checkpoint to halfway to the
    next; the start covers [0, d1/2] and the end covers [(d(n-1) + D)/2, D]. The
    arithmetic is exact (``Decimal``), so the segments add up to the route distance
    with no rounding drift.

    IMPLEMENTATION DECISION (numbering): the start is sequence 0 and the regular
    checkpoint at k x interval is sequence k, matching the spec v1.0 §11 example
    (``route_1_cp_001`` at the first interval); the end takes the next number.
    """
    if interval_miles not in SUPPORTED_INTERVALS_MILES:
        raise DomainError(
            f"checkpoint interval must be one of {SUPPORTED_INTERVALS_MILES} miles, "
            f"got {interval_miles}"
        )

    total = Decimal(str(route.distance_miles))
    distances = _checkpoint_distances(total, Decimal(interval_miles))
    segments = _segment_miles(distances, total)
    last = len(distances) - 1

    return tuple(
        Checkpoint(
            sequence=sequence,
            checkpoint_id=f"{route.route_id}_cp_{sequence:03d}",
            distance_from_start_miles=distance,
            route_pct=float(distance / total * 100),
            position=point_at_distance(route.geometry, float(distance)),
            segment_miles=segment,
            is_endpoint=sequence in (0, last),
        )
        for sequence, (distance, segment) in enumerate(zip(distances, segments, strict=True))
    )


def _checkpoint_distances(total: Decimal, interval: Decimal) -> list[Decimal]:
    """0, every multiple of the interval strictly below the total, then the total."""
    distances = [Decimal(0)]
    next_distance = interval
    while next_distance < total:
        distances.append(next_distance)
        next_distance += interval
    distances.append(total)
    return distances


def _segment_miles(distances: list[Decimal], total: Decimal) -> list[Decimal]:
    """Miles each checkpoint represents under the midpoint rule.

    Boundaries are 0, the midpoints between neighbours, and the total; each segment
    is the gap between consecutive boundaries, so the segments telescope to the total.
    """
    boundaries = [Decimal(0)]
    boundaries += [(a + b) / 2 for a, b in pairwise(distances)]
    boundaries.append(total)
    return [end - start for start, end in pairwise(boundaries)]
