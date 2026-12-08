/* Generated from backend/trips/api/schema/analyze_response.schema.json.
 * Do not edit: change the schema, then run `npm run gen:types`. */

/**
 * This interface was referenced by `AnalyzeTripResponse`'s JSON-Schema
 * via the `definition` "OffsetDateTime".
 */
export type OffsetDateTime = string;
/**
 * [lon, lat]
 *
 * @minItems 2
 * @maxItems 2
 *
 * This interface was referenced by `AnalyzeTripResponse`'s JSON-Schema
 * via the `definition` "Coordinates".
 */
export type Coordinates = [number, number];
/**
 * This interface was referenced by `AnalyzeTripResponse`'s JSON-Schema
 * via the `definition` "Miles".
 */
export type Miles = number;
/**
 * This interface was referenced by `AnalyzeTripResponse`'s JSON-Schema
 * via the `definition` "UtcDateTime".
 */
export type UtcDateTime = string;
/**
 * This interface was referenced by `AnalyzeTripResponse`'s JSON-Schema
 * via the `definition` "NullableNumber".
 */
export type NullableNumber = number | null;
/**
 * This interface was referenced by `AnalyzeTripResponse`'s JSON-Schema
 * via the `definition` "RiskLabel".
 */
export type RiskLabel = "Low" | "Moderate" | "High" | "Severe" | "No Travel" | "Unknown";

/**
 * 200 response of POST /api/trips/analyze/. Coordinates are [lon, lat]. Times are ISO 8601; trip, ETA and arrival times carry the origin's UTC offset, corridor hours are UTC. null means unknown, never zero.
 */
export interface AnalyzeTripResponse {
  trip: {
    origin: TripPlace;
    destination: TripPlace;
    origin_timezone: string;
    departure_time: OffsetDateTime;
    load_weight_lb: number;
    checkpoint_interval_miles: 10 | 25 | 50;
    include_rest_breaks: boolean;
  };
  recommendation: {
    route_id: string;
    label: string;
    reason: string;
  };
  /**
   * In the routing provider's order; rank 1 is the recommended route.
   *
   * @minItems 1
   * @maxItems 3
   */
  routes: [Route] | [Route, Route] | [Route, Route, Route];
  corridor: Corridor;
  warnings: Warning[];
}
/**
 * This interface was referenced by `AnalyzeTripResponse`'s JSON-Schema
 * via the `definition` "TripPlace".
 */
export interface TripPlace {
  label: string;
  lat: number;
  lon: number;
}
/**
 * This interface was referenced by `AnalyzeTripResponse`'s JSON-Schema
 * via the `definition` "Route".
 */
export interface Route {
  route_id: string;
  label: string;
  rank: number;
  recommended: boolean;
  source: "provider" | "via_point_alternative" | "dev_fixture";
  distance_miles: number;
  /**
   * Driving time. arrival_time also includes the rest stops, if any.
   */
  duration_seconds: number;
  arrival_time: OffsetDateTime;
  eta_method: "provider_sections" | "distance_weighted";
  /**
   * Simplified for display (at most 1,500 points); calculations use the full provider geometry.
   */
  geometry: {
    type: "LineString";
    coordinates: Coordinates[];
  };
  summary: RouteSummary;
  /**
   * @minItems 2
   */
  checkpoints: [Checkpoint, Checkpoint, ...Checkpoint[]];
  /**
   * Truck position at departure + 0 h ... + 48 h (49 entries).
   */
  positions_by_hour: TruckPosition[];
  /**
   * Approximate rest stops in route order; empty unless the trip includes rest breaks.
   */
  rest_stops: RestStop[];
}
/**
 * Miles and average risk rounded to 0.1, exactly as ranked.
 *
 * This interface was referenced by `AnalyzeTripResponse`'s JSON-Schema
 * via the `definition` "RouteSummary".
 */
export interface RouteSummary {
  total_miles: Miles;
  no_travel_miles: Miles;
  severe_miles: Miles;
  high_miles: Miles;
  moderate_miles: Miles;
  low_miles: Miles;
  unknown_miles: Miles;
  /**
   * 0 (Low) to 4 (No Travel); null when no checkpoint has a forecast.
   */
  average_risk_score: number | null;
  forecast_coverage_pct: number;
  incomplete: boolean;
  has_no_travel: boolean;
  exceeds_11h_driving: boolean;
}
/**
 * This interface was referenced by `AnalyzeTripResponse`'s JSON-Schema
 * via the `definition` "Checkpoint".
 */
export interface Checkpoint {
  checkpoint_id: string;
  sequence: number;
  is_endpoint: boolean;
  distance_from_start_miles: Miles;
  segment_miles: Miles;
  route_pct: number;
  latitude: number;
  longitude: number;
  eta: OffsetDateTime;
  /**
   * The forecast hours the weather values were read from. wind: the hour nearest the ETA (half past rounds up). totals (rain, snow, gusts): the hour that closes the ETA's hour, because an hourly total stamped T covers T-1h to T.
   */
  forecast_hours: {
    wind: UtcDateTime;
    totals: UtcDateTime;
  };
  /**
   * Values at the ETA's forecast hour. rain_in_hr is rain + showers. Gusts are for display only.
   */
  weather: {
    wind_mph: NullableNumber;
    wind_gusts_mph: NullableNumber;
    rain_in_hr: NullableNumber;
    snow_in_hr: NullableNumber;
  };
  risk: {
    wind: RiskLabel;
    rain: RiskLabel;
    snow: RiskLabel;
    overall: RiskLabel;
  };
}
/**
 * This interface was referenced by `AnalyzeTripResponse`'s JSON-Schema
 * via the `definition` "TruckPosition".
 */
export interface TruckPosition {
  coordinates: Coordinates;
  distance_from_start_miles: Miles;
  arrived: boolean;
}
/**
 * This interface was referenced by `AnalyzeTripResponse`'s JSON-Schema
 * via the `definition` "RestStop".
 */
export interface RestStop {
  /**
   * break: 30 minutes after 8 h of driving; rest: 10 hours after 11 h.
   */
  kind: "break" | "rest";
  start_time: OffsetDateTime;
  duration_seconds: number;
  distance_from_start_miles: Miles;
}
/**
 * Heatmap grid: risk_score[point][hour], 0-4, null = no forecast. hours[0] is the departure hour (UTC, rounded down).
 *
 * This interface was referenced by `AnalyzeTripResponse`'s JSON-Schema
 * via the `definition` "Corridor".
 */
export interface Corridor {
  hours: UtcDateTime[];
  points: Coordinates[];
  risk_score: (number | null)[][];
  legend: string;
  /**
   * Grid cell size; null when the corridor was left out to stay within the weather request limit.
   */
  cell_size_deg: number | null;
}
/**
 * This interface was referenced by `AnalyzeTripResponse`'s JSON-Schema
 * via the `definition` "Warning".
 */
export interface Warning {
  code:
    | "fewer_routes"
    | "weather_unavailable"
    | "missing_forecast"
    | "driving_limit"
    | "all_routes_no_travel"
    | "weather_grid"
    | "dev_fixture";
  severity: "info" | "warning" | "danger";
  message: string;
}
