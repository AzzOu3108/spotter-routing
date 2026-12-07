import type { AnalyzeTripRequest, AnalyzeTripResponse } from '../types/api'
import { apiRequest } from './client'

/**
 * A long trip calls the routing provider several times and fetches forecasts for up to
 * 250 locations, so the analysis gets more time than a normal request.
 */
export const ANALYZE_TIMEOUT_MS = 60_000

/** `POST /api/trips/analyze/`. */
export function analyzeTrip(request: AnalyzeTripRequest, signal?: AbortSignal): Promise<AnalyzeTripResponse> {
  return apiRequest<AnalyzeTripResponse>('/api/trips/analyze/', {
    method: 'POST',
    body: request,
    timeoutMs: ANALYZE_TIMEOUT_MS,
    signal,
  })
}
