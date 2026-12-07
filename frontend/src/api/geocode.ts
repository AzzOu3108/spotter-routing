import type { GeocodeResponse, PlaceSuggestion } from '../types/api'
import { apiRequest } from './client'

/** The backend refuses shorter queries (backend/README.md). */
export const MIN_PLACE_QUERY_LENGTH = 3

/** `GET /api/geocode/?q=`: up to 5 US places, each with its time zone. */
export async function searchPlaces(query: string, signal?: AbortSignal): Promise<PlaceSuggestion[]> {
  const response = await apiRequest<GeocodeResponse>('/api/geocode/', {
    query: { q: query },
    timeoutMs: 8_000,
    signal,
  })
  return response.results
}
