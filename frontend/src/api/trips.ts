import type { AnalyzeTripRequest, AnalyzeTripResponse, AnalyzeTripWithWeather, WeatherPlan } from '../types/api'
import { apiRequest } from './client'

/**
 * A long trip calls the routing provider several times and may fetch forecasts for up
 * to 250 locations, so the analysis gets more time than a normal request.
 */
export const ANALYZE_TIMEOUT_MS = 60_000

/**
 * `POST /api/trips/weather-plan/`: the Open-Meteo requests for this trip. It finds the
 * routes, the slow part, so it gets the analysis's time.
 */
export function requestWeatherPlan(request: AnalyzeTripRequest, signal?: AbortSignal): Promise<WeatherPlan> {
  return apiRequest<WeatherPlan>('/api/trips/weather-plan/', {
    method: 'POST',
    body: request,
    timeoutMs: ANALYZE_TIMEOUT_MS,
    signal,
  })
}

/**
 * `POST /api/trips/analyze/`. With `weather_forecasts`, the backend fetches only the
 * cells they do not cover.
 */
export function analyzeTrip(
  request: AnalyzeTripRequest | AnalyzeTripWithWeather,
  signal?: AbortSignal,
): Promise<AnalyzeTripResponse> {
  return apiRequest<AnalyzeTripResponse>('/api/trips/analyze/', {
    method: 'POST',
    body: request,
    timeoutMs: ANALYZE_TIMEOUT_MS,
    signal,
  })
}
