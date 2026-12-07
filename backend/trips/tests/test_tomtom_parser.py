"""Tests for the TomTom routing response parser (DEV-15, reused by DEV-17)."""

import gzip
import json
import logging
import math
from pathlib import Path

import pytest

from trips.domain.eta import EtaMethod, build_timeline
from trips.domain.models import LatLon, RouteSource
from trips.providers.errors import NoRouteError, ProviderError
from trips.providers.routing.tomtom_parser import METERS_PER_MILE, parse_routes

RECORDINGS = Path(__file__).parent / "fixtures" / "providers" / "tomtom"
ONE_DEGREE_METERS = 111_195  # along the equator, as the provider would report it


def _point(lat: float, lon: float) -> dict[str, float]:
    return {"latitude": lat, "longitude": lon}


def _route(
    legs: list[list[dict[str, float]]] | None = None,
    meters: object = ONE_DEGREE_METERS,
    seconds: object = 3600,
    progress: object = None,
) -> dict[str, object]:
    route: dict[str, object] = {
        "summary": {"lengthInMeters": meters, "travelTimeInSeconds": seconds},
        "legs": [{"points": points} for points in (legs or [[_point(0, 0), _point(0, 1)]])],
    }
    if progress is not None:
        route["progress"] = progress
    return route


def _payload(*routes: object) -> dict[str, object]:
    return {"formatVersion": "0.0.12", "routes": list(routes)}


def _progress(*entries: tuple[float, float]) -> list[dict[str, float]]:
    return [{"distanceInMeters": m, "travelTimeInSeconds": s} for m, s in entries]


def _recording(name: str) -> object:
    with gzip.open(RECORDINGS / f"{name}.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


# --- Shape of a parsed route --------------------------------------------------------------


def test_routes_keep_provider_order_distance_and_duration() -> None:
    routes = parse_routes(
        _payload(_route(meters=ONE_DEGREE_METERS), _route(meters=ONE_DEGREE_METERS + 500)),
        RouteSource.PROVIDER,
    )

    assert [r.route_id for r in routes] == ["route_1", "route_2"]
    assert routes[0].distance_miles == ONE_DEGREE_METERS / METERS_PER_MILE
    assert routes[1].distance_miles == (ONE_DEGREE_METERS + 500) / METERS_PER_MILE
    assert routes[0].duration_seconds == 3600
    assert all(r.source is RouteSource.PROVIDER for r in routes)
    # The geometry is scaled to the provider's distance (the authority for length).
    assert routes[1].geometry.total_miles == routes[1].distance_miles


def test_points_of_all_legs_are_joined_in_order() -> None:
    legs = [[_point(0, 0), _point(0, 1)], [_point(0, 1), _point(1, 1)]]
    (route,) = parse_routes(_payload(_route(legs=legs, meters=222_390)), RouteSource.PROVIDER)

    assert route.geometry.coordinates == (
        LatLon(0, 0),
        LatLon(0, 1),
        LatLon(0, 1),
        LatLon(1, 1),
    )


def test_source_is_passed_through() -> None:
    (route,) = parse_routes(_payload(_route()), RouteSource.DEV_FIXTURE)
    assert route.source is RouteSource.DEV_FIXTURE


# --- Sections from progress -----------------------------------------------------------------


def test_progress_becomes_sections_between_consecutive_entries() -> None:
    mile = METERS_PER_MILE
    progress = _progress((0, 0), (mile, 60), (mile, 60), (3 * mile, 180), (3 * mile, 200))
    (route,) = parse_routes(
        _payload(_route(meters=3 * mile, seconds=200, progress=progress)), RouteSource.PROVIDER
    )

    # (0, 0) and the repeated entry add nothing; a stop with no distance is kept.
    assert [(s.distance_miles, s.duration_seconds) for s in route.sections] == [
        (1.0, 60.0),
        (2.0, 120.0),
        (0.0, 20.0),
    ]
    assert build_timeline(route).method is EtaMethod.PROVIDER_SECTIONS


def test_route_without_progress_falls_back_to_distance_weighted_eta() -> None:
    (route,) = parse_routes(_payload(_route()), RouteSource.PROVIDER)
    assert route.sections == ()
    assert build_timeline(route).method is EtaMethod.DISTANCE_WEIGHTED


@pytest.mark.parametrize(
    "progress",
    [
        "not a list",
        _progress((0, 0), (2000, 60), (1000, 120)),  # distance goes backwards
        [{"distanceInMeters": 10}],  # missing time
        [{"distanceInMeters": "10", "travelTimeInSeconds": 5}],
    ],
)
def test_unusable_progress_is_dropped_with_a_warning(
    progress: object, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="trips.providers.routing.tomtom_parser"):
        (route,) = parse_routes(_payload(_route(progress=progress)), RouteSource.PROVIDER)

    assert route.sections == ()
    assert "route_1 has unusable TomTom progress" in caplog.text


# --- Invalid responses ---------------------------------------------------------------------


def test_no_routes_means_no_route() -> None:
    with pytest.raises(NoRouteError, match="found no route"):
        parse_routes(_payload(), RouteSource.PROVIDER)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (None, "missing 'routes'"),
        ([], "missing 'routes'"),
        ({"routes": {}}, "'routes' must be a list"),
        (_payload({"legs": []}), "missing 'summary'"),
        (_payload(_route(meters="111195")), "'lengthInMeters' must be a finite number"),
        (_payload(_route(seconds=True)), "'travelTimeInSeconds' must be a finite number"),
        (_payload(_route(meters=math.nan)), "'lengthInMeters' must be a finite number"),
        (_payload(_route(meters=math.inf)), "'lengthInMeters' must be a finite number"),
        (_payload(_route(legs=[[{"latitude": 0}, _point(0, 1)]])), "missing 'longitude'"),
        (_payload(_route(legs=[[_point(95, 0), _point(0, 1)]])), "unusable route"),
        (_payload(_route(legs=[[_point(0, 0)]])), "unusable route"),
        (_payload(_route(legs=[[_point(0, 0), _point(0, 0)]])), "unusable route"),
        (_payload(_route(meters=0)), "unusable route"),
        (_payload(_route(seconds=-5)), "unusable route"),
    ],
)
def test_malformed_responses_raise_provider_error(payload: object, message: str) -> None:
    with pytest.raises(ProviderError, match=message):
        parse_routes(payload, RouteSource.PROVIDER)


# --- Recorded TomTom responses -------------------------------------------------------------


def test_recorded_chicago_denver_truck_routes() -> None:
    recording = _recording("tomtom_chi_den_truck_alt2_progress")
    routes = parse_routes(recording, RouteSource.PROVIDER)

    assert len(routes) == 3
    for route, raw in zip(routes, recording["routes"], strict=True):  # type: ignore[index]
        summary = raw["summary"]
        assert route.distance_miles == summary["lengthInMeters"] / METERS_PER_MILE
        assert route.duration_seconds == summary["travelTimeInSeconds"]
        assert len(route.geometry.coordinates) == len(raw["legs"][0]["points"])
        # The last progress entry equals the summary, so the sections add up exactly.
        assert math.isclose(sum(s.distance_miles for s in route.sections), route.distance_miles)
        assert sum(s.duration_seconds for s in route.sections) == route.duration_seconds
        assert build_timeline(route).method is EtaMethod.PROVIDER_SECTIONS


def test_recorded_chicago_milwaukee_routes_have_no_progress() -> None:
    routes = parse_routes(_recording("tomtom_chi_mke_truck_alt2"), RouteSource.PROVIDER)
    assert len(routes) == 3
    assert all(r.sections == () for r in routes)
