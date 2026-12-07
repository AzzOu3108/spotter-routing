import { apiRequest } from './client'

export interface HealthResponse {
  status: 'ok'
}

/** `GET /api/health/`: whether the backend is up (it calls no provider). */
export function getHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return apiRequest<HealthResponse>('/api/health/', { timeoutMs: 5_000, signal })
}
