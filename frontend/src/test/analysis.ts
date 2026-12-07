/**
 * A small analysis response for tests, typed by the generated API types so it stays in
 * step with the backend schema. Denver to Chicago, departing 08:00 MST on 8 Dec 2026.
 */
import type { AnalyzeTripResponse, Checkpoint, RiskLabel, Route } from '../types/api'

interface CheckpointSpec {
  at: [number, number] // [lon, lat]
  miles: number
  eta: string
  risk: RiskLabel
  weather?: Partial<Checkpoint['weather']>
  risks?: Partial<Omit<Checkpoint['risk'], 'overall'>>
  forecastHours?: Checkpoint['forecast_hours']
}

function checkpoints(routeId: string, specs: CheckpointSpec[]): Route['checkpoints'] {
  const total = specs[specs.length - 1]?.miles ?? 0
  const list = specs.map((spec, index) => ({
    checkpoint_id: `${routeId}_cp_${String(index).padStart(3, '0')}`,
    sequence: index,
    is_endpoint: index === 0 || index === specs.length - 1,
    distance_from_start_miles: spec.miles,
    segment_miles: 25,
    route_pct: total === 0 ? 0 : (spec.miles / total) * 100,
    latitude: spec.at[1],
    longitude: spec.at[0],
    eta: spec.eta,
    forecast_hours: spec.forecastHours ?? { wind: '2026-12-08T15:00:00Z', totals: '2026-12-08T15:00:00Z' },
    weather: {
      wind_mph: spec.risk === 'Unknown' ? null : 12,
      wind_gusts_mph: spec.risk === 'Unknown' ? null : 20,
      rain_in_hr: spec.risk === 'Unknown' ? null : 0,
      snow_in_hr: spec.risk === 'Unknown' ? null : 0,
      ...spec.weather,
    },
    risk: {
      wind: spec.risk === 'Unknown' ? 'Unknown' : 'Low',
      rain: spec.risk === 'Unknown' ? 'Unknown' : 'Low',
      snow: spec.risk === 'Unknown' ? 'Unknown' : 'Low',
      ...spec.risks,
      overall: spec.risk,
    },
  }))
  return list as Route['checkpoints']
}

function route(index: number, coordinates: [number, number][], specs: CheckpointSpec[]): Route {
  const routeId = `route_${index}`
  return {
    route_id: routeId,
    label: `Route ${index}`,
    rank: index,
    recommended: index === 1,
    source: 'provider',
    distance_miles: specs[specs.length - 1]?.miles ?? 0,
    duration_seconds: 50_000 + index * 1_000,
    arrival_time: specs[specs.length - 1]?.eta ?? '',
    eta_method: 'provider_sections',
    geometry: { type: 'LineString', coordinates },
    summary: {
      total_miles: 1000,
      no_travel_miles: 0,
      severe_miles: 0,
      high_miles: 0,
      moderate_miles: 0,
      low_miles: 1000,
      unknown_miles: 0,
      average_risk_score: 0,
      forecast_coverage_pct: 100,
      incomplete: false,
      has_no_travel: false,
      exceeds_11h_driving: true,
    },
    checkpoints: checkpoints(routeId, specs),
    positions_by_hour: [],
  }
}

const DENVER: [number, number] = [-104.9903, 39.7392]
const CHICAGO: [number, number] = [-87.6298, 41.8781]

export const ROUTE_1 = route(
  1,
  [DENVER, [-100.0, 40.8], [-95.9, 41.25], CHICAGO],
  [
    {
      at: DENVER,
      miles: 0,
      eta: '2026-12-08T08:00:00-07:00',
      risk: 'Low',
      forecastHours: { wind: '2026-12-08T15:00:00Z', totals: '2026-12-08T15:00:00Z' },
    },
    {
      at: [-100.0, 40.8],
      miles: 280.5,
      eta: '2026-12-08T12:20:00-07:00',
      risk: 'High',
      weather: { wind_mph: 41.3, wind_gusts_mph: 55.9, rain_in_hr: 0.12, snow_in_hr: 0 },
      risks: { wind: 'High', rain: 'Moderate' },
      forecastHours: { wind: '2026-12-08T19:00:00Z', totals: '2026-12-08T20:00:00Z' },
    },
    { at: [-95.9, 41.25], miles: 520, eta: '2026-12-08T16:00:00-07:00', risk: 'No Travel' },
    { at: CHICAGO, miles: 1003.2, eta: '2026-12-09T00:10:00-07:00', risk: 'Unknown' },
  ],
)

export const ROUTE_2 = route(
  2,
  [DENVER, [-98.0, 38.9], [-90.2, 38.6], CHICAGO],
  [
    { at: DENVER, miles: 0, eta: '2026-12-08T08:00:00-07:00', risk: 'Low' },
    { at: [-98.0, 38.9], miles: 400, eta: '2026-12-08T14:00:00-07:00', risk: 'Moderate' },
    { at: CHICAGO, miles: 1090, eta: '2026-12-09T01:00:00-07:00', risk: 'Severe' },
  ],
)

export const ROUTE_3 = route(
  3,
  [DENVER, [-101.5, 43.1], [-93.1, 44.9], CHICAGO],
  [
    { at: DENVER, miles: 0, eta: '2026-12-08T08:00:00-07:00', risk: 'Low' },
    { at: CHICAGO, miles: 1150, eta: '2026-12-09T02:00:00-07:00', risk: 'Low' },
  ],
)

export const ANALYSIS: AnalyzeTripResponse = {
  trip: {
    origin: { label: 'Denver, CO', lat: 39.7392, lon: -104.9903 },
    destination: { label: 'Chicago, IL', lat: 41.8781, lon: -87.6298 },
    origin_timezone: 'America/Denver',
    departure_time: '2026-12-08T08:00:00-07:00',
    load_weight_lb: 35000,
    checkpoint_interval_miles: 25,
  },
  recommendation: { route_id: 'route_1', label: 'Route 1', reason: 'Fewest miles in high-risk weather.' },
  routes: [ROUTE_1, ROUTE_2, ROUTE_3],
  corridor: { hours: [], points: [], risk_score: [], legend: '0 Low to 4 No Travel', cell_size_deg: null },
  warnings: [],
}

/** The same analysis with only the first `count` routes. */
export function withRoutes(count: 1 | 2): AnalyzeTripResponse {
  return {
    ...ANALYSIS,
    routes: count === 1 ? [ROUTE_1] : [ROUTE_1, ROUTE_2],
  }
}
