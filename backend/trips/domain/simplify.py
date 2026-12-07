"""Route line simplification for display (spec: about 1,500 points per route at most).

IMPLEMENTATION DECISION: Ramer-Douglas-Peucker, keeping the first and last points and
every point that bends the line more than a tolerance. The tolerance starts at about
5 m and doubles until the line fits the point budget, so short routes keep their
detail and long routes lose only invisible wiggles. Only the map line is
simplified; checkpoints, distances and ETAs always use the full provider geometry.
"""

import math
from collections.abc import Sequence

from trips.domain.errors import DomainError
from trips.domain.models import LatLon

DEFAULT_MAX_POINTS = 1500
_START_TOLERANCE_DEG = 0.00005  # about 5 m of latitude


def simplify_line(
    points: Sequence[LatLon], max_points: int = DEFAULT_MAX_POINTS
) -> tuple[LatLon, ...]:
    """At most ``max_points`` points of ``points``, ends kept, in the original order."""
    if max_points < 2:
        raise DomainError(f"max_points must be at least 2, got {max_points}")
    if len(points) <= max_points:
        return tuple(points)

    # Planar coordinates with longitude scaled to the route's mean latitude, so a
    # tolerance means roughly the same ground distance east-west and north-south.
    scale = math.cos(math.radians(sum(p.lat for p in points) / len(points)))
    xs = [p.lon * scale for p in points]
    ys = [p.lat for p in points]

    tolerance = _START_TOLERANCE_DEG
    while True:
        kept = _douglas_peucker(xs, ys, tolerance)
        if len(kept) <= max_points:
            return tuple(points[i] for i in kept)
        tolerance *= 2


def _douglas_peucker(xs: list[float], ys: list[float], tolerance: float) -> list[int]:
    """Indices kept by Ramer-Douglas-Peucker (iterative, so long lines cannot recurse deep)."""
    last = len(xs) - 1
    keep = [False] * len(xs)
    keep[0] = keep[last] = True
    stack = [(0, last)]
    tolerance_sq = tolerance * tolerance
    while stack:
        start, end = stack.pop()
        x0, y0, x1, y1 = xs[start], ys[start], xs[end], ys[end]
        dx, dy = x1 - x0, y1 - y0
        length_sq = dx * dx + dy * dy
        farthest, farthest_sq = -1, tolerance_sq
        for i in range(start + 1, end):
            px, py = xs[i] - x0, ys[i] - y0
            if length_sq == 0.0:
                dist_sq = px * px + py * py
            else:
                # Squared distance to the segment (clamped to its ends).
                t = max(0.0, min(1.0, (px * dx + py * dy) / length_sq))
                ex, ey = px - t * dx, py - t * dy
                dist_sq = ex * ex + ey * ey
            if dist_sq > farthest_sq:
                farthest, farthest_sq = i, dist_sq
        if farthest != -1:
            keep[farthest] = True
            stack.append((start, farthest))
            stack.append((farthest, end))
    return [i for i, kept in enumerate(keep) if kept]
