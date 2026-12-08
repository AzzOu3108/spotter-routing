/**
 * API types. The analysis response is generated from the backend's JSON Schema
 * (`npm run gen:types`); the small request and geocode shapes are written here and
 * mirror backend/README.md.
 */

export type * from './analyze-response.generated'

export type CheckpointIntervalMiles = 10 | 25 | 50

/** A place picked from the suggestions; the backend checks it is in the US. */
export interface TripPlaceInput {
  label: string
  lat: number
  lon: number
}

/** Body of `POST /api/trips/weather-plan/`, and of `POST /api/trips/analyze/` without forecasts. */
export interface AnalyzeTripRequest {
  origin: TripPlaceInput
  destination: TripPlaceInput
  /** ISO 8601 with the origin's UTC offset, such as 2026-12-08T08:00:00-06:00. */
  departure_time: string
  load_weight_lb: number
  checkpoint_interval_miles: CheckpointIntervalMiles
  /** Approximate US hours-of-service rest stops in the ETAs (DEV-28). */
  include_rest_breaks: boolean
}

/** One weather cell of the plan, in the order Open-Meteo answers it. */
export interface WeatherCell {
  lat: number
  lon: number
}

/** One Open-Meteo request: `url` with these query parameters, answering for `cells`. */
export interface ForecastRequest {
  cells: WeatherCell[]
  params: Record<string, string>
}

/** `POST /api/trips/weather-plan/`: the requests the browser makes itself. */
export interface WeatherPlan {
  url: string
  requests: ForecastRequest[]
}

/**
 * One location of an Open-Meteo answer, sent on to the backend as it came. The backend
 * checks the units, hours and values, so the browser does not read them.
 */
export interface OpenMeteoLocation {
  utc_offset_seconds: unknown
  hourly_units: unknown
  hourly: unknown
}

/** A forecast the browser fetched, for the cell at `lat`, `lon`. */
export interface SuppliedForecast extends WeatherCell {
  forecast: OpenMeteoLocation
}

/** Body of `POST /api/trips/analyze/` with the forecasts the browser fetched. */
export interface AnalyzeTripWithWeather extends AnalyzeTripRequest {
  weather_forecasts: SuppliedForecast[]
}

/** One suggestion from `GET /api/geocode/?q=`. */
export interface PlaceSuggestion {
  id: string
  label: string
  /** Two-letter US state code. */
  state: string
  lat: number
  lon: number
  /** IANA time zone, such as America/Chicago. */
  timezone: string
}

export interface GeocodeResponse {
  results: PlaceSuggestion[]
}
