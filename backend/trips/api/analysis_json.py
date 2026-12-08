"""JSON for ``POST /api/trips/analyze/``: the response shape and nothing else.

The shape is defined in ``trips/api/schema/analyze_response.schema.json``, which the
frontend types are generated from; tests validate every response against it.
Coordinates are ``[lon, lat]`` (GeoJSON order) everywhere in the response.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from trips.domain.eta import RestStop, TruckPosition
from trips.domain.forecast_hour import hour_for_hourly_total, hour_for_instantaneous
from trips.domain.models import LatLon, WeatherSample
from trips.domain.ranking import RouteSummary
from trips.domain.risk import RiskAssessment, risk_label
from trips.services.analyze_trip import (
    CheckpointResult,
    RouteResult,
    TripAnalysis,
    TripEndpoint,
)


def analysis_json(analysis: TripAnalysis) -> dict[str, Any]:
    request = analysis.request
    corridor = analysis.corridor
    return {
        "trip": {
            "origin": _endpoint(request.origin),
            "destination": _endpoint(request.destination),
            "origin_timezone": request.origin_timezone,
            "departure_time": _time(request.departure),
            "load_weight_lb": request.load_weight_lb,
            "checkpoint_interval_miles": request.checkpoint_interval_miles,
            "include_rest_breaks": request.include_rest_breaks,
        },
        "recommendation": {
            "route_id": analysis.recommendation.route_id,
            "label": analysis.recommendation.label,
            "reason": analysis.recommendation.reason,
        },
        "routes": [_route(route, request.departure) for route in analysis.routes],
        "corridor": {
            "hours": [_utc(hour) for hour in corridor.hours_utc],
            "points": [_coordinates(point) for point in corridor.points],
            "risk_score": [list(scores) for scores in corridor.risk_scores],
            "legend": corridor.legend,
            "cell_size_deg": corridor.cell_size_deg,
        },
        "warnings": [
            {"code": w.code.value, "severity": w.severity.value, "message": w.message}
            for w in analysis.warnings
        ],
    }


def _endpoint(endpoint: TripEndpoint) -> dict[str, Any]:
    return {"label": endpoint.label, "lat": endpoint.position.lat, "lon": endpoint.position.lon}


def _route(result: RouteResult, departure: datetime) -> dict[str, Any]:
    route = result.route
    return {
        "route_id": route.route_id,
        "label": result.label,
        "rank": result.rank,
        "recommended": result.recommended,
        "source": route.source.value,
        "distance_miles": route.distance_miles,
        "duration_seconds": route.duration_seconds,
        "arrival_time": _time(result.arrival),
        "eta_method": result.eta_method.value,
        "geometry": {
            "type": "LineString",
            "coordinates": [_coordinates(point) for point in result.display_line],
        },
        "summary": _summary(result.summary, result.exceeds_driving_limit),
        "checkpoints": [_checkpoint(c) for c in result.checkpoints],
        "positions_by_hour": [_position(p) for p in result.positions_by_hour],
        "rest_stops": [_rest_stop(s, departure) for s in result.rest_stops],
    }


def _summary(summary: RouteSummary, exceeds_driving_limit: bool) -> dict[str, Any]:
    return {
        "total_miles": float(summary.total_miles),
        "no_travel_miles": float(summary.no_travel_miles),
        "severe_miles": float(summary.severe_miles),
        "high_miles": float(summary.high_miles),
        "moderate_miles": float(summary.moderate_miles),
        "low_miles": float(summary.low_miles),
        "unknown_miles": float(summary.unknown_miles),
        "average_risk_score": _number(summary.average_risk_score),
        "forecast_coverage_pct": float(summary.forecast_coverage_pct),
        "incomplete": summary.incomplete,
        "has_no_travel": summary.has_no_travel,
        "exceeds_11h_driving": exceeds_driving_limit,
    }


def _checkpoint(result: CheckpointResult) -> dict[str, Any]:
    checkpoint = result.checkpoint
    return {
        "checkpoint_id": checkpoint.checkpoint_id,
        "sequence": checkpoint.sequence,
        "is_endpoint": checkpoint.is_endpoint,
        "distance_from_start_miles": float(checkpoint.distance_from_start_miles),
        "segment_miles": float(checkpoint.segment_miles),
        "route_pct": checkpoint.route_pct,
        "latitude": checkpoint.position.lat,
        "longitude": checkpoint.position.lon,
        "eta": _time(result.eta),
        # The forecast hours the values were read from, so the UI can show them
        # without repeating the selection rule (trips/domain/forecast_hour.py).
        "forecast_hours": {
            "wind": _utc(hour_for_instantaneous(result.eta)),
            "totals": _utc(hour_for_hourly_total(result.eta)),
        },
        "weather": _weather(result.weather),
        "risk": _risk(result.risk),
    }


def _weather(sample: WeatherSample) -> dict[str, float | None]:
    return {
        "wind_mph": sample.wind_speed_mph,
        "wind_gusts_mph": sample.wind_gusts_mph,
        # Rain intensity is rain + showers, as classified (spec v1.1 §F). Added as
        # decimals so the shown value is the one the rules compared.
        "rain_in_hr": _sum(sample.rain_in_per_hr, sample.showers_in_per_hr),
        "snow_in_hr": sample.snowfall_in_per_hr,
    }


def _risk(risk: RiskAssessment) -> dict[str, str]:
    return {
        "wind": risk_label(risk.wind),
        "rain": risk_label(risk.rain),
        "snow": risk_label(risk.snow),
        "overall": risk_label(risk.overall),
    }


def _rest_stop(stop: RestStop, departure: datetime) -> dict[str, Any]:
    # In UTC, then in the departure's offset, as the ETAs are (domain/eta.py).
    starts_at = departure.astimezone(UTC) + timedelta(seconds=round(stop.starts_after_seconds))
    return {
        "kind": stop.kind.value,
        "start_time": _time(starts_at.astimezone(departure.tzinfo)),
        "duration_seconds": round(stop.duration_seconds),
        "distance_from_start_miles": round(stop.distance_from_start_miles, 1),
    }


def _position(position: TruckPosition) -> dict[str, Any]:
    return {
        "coordinates": _coordinates(position.position),
        "distance_from_start_miles": round(position.distance_from_start_miles, 1),
        "arrived": position.arrived,
    }


def _coordinates(point: LatLon) -> list[float]:
    return [round(point.lon, 6), round(point.lat, 6)]


def _sum(a: float | None, b: float | None) -> float | None:
    if a is None or b is None:
        return None
    return float(Decimal(str(a)) + Decimal(str(b)))


def _number(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def _time(value: datetime) -> str:
    """ISO 8601 with the value's own UTC offset, to the second."""
    return value.isoformat(timespec="seconds")


def _utc(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
