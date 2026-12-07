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

/** Body of `POST /api/trips/analyze/`. */
export interface AnalyzeTripRequest {
  origin: TripPlaceInput
  destination: TripPlaceInput
  /** ISO 8601 with the origin's UTC offset, such as 2026-12-08T08:00:00-06:00. */
  departure_time: string
  load_weight_lb: number
  checkpoint_interval_miles: CheckpointIntervalMiles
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
