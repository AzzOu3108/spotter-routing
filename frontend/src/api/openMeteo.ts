/**
 * Fetches the forecasts of a weather plan from Open-Meteo, in the browser (DEV-35).
 *
 * Open-Meteo's free tier limits calls per IP address. The server's host shares its
 * outgoing address with many other apps, so its own requests are mostly refused (HTTP
 * 429). The visitor's browser has an address of its own. Open-Meteo needs no key and
 * allows cross-origin requests.
 *
 * A request that fails (refused, timed out, offline, or an answer of the wrong length)
 * is skipped: the backend fetches the cells it is missing itself, and says so when it
 * cannot. Only cancelling the analysis stops the whole fetch.
 */

import type { OpenMeteoLocation, SuppliedForecast, WeatherPlan } from '../types/api'

/** One request covers up to 200 locations; it normally answers in 1 to 3 seconds. */
export const FORECAST_TIMEOUT_MS = 20_000

export async function fetchPlannedForecasts(plan: WeatherPlan, signal?: AbortSignal): Promise<SuppliedForecast[]> {
  const answers = await Promise.all(
    plan.requests.map(async ({ cells, params }) => {
      const locations = await fetchLocations(`${plan.url}?${new URLSearchParams(params).toString()}`, signal)
      if (locations === null || locations.length !== cells.length) return []
      return cells.map((cell, index) => ({ lat: cell.lat, lon: cell.lon, forecast: locations[index]! }))
    }),
  )
  return answers.flat()
}

/** The locations of one answer, in request order, or `null` when the request failed. */
async function fetchLocations(url: string, signal?: AbortSignal): Promise<OpenMeteoLocation[] | null> {
  if (signal?.aborted) throw signal.reason
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), FORECAST_TIMEOUT_MS)
  const forwardAbort = () => controller.abort(signal?.reason)
  signal?.addEventListener('abort', forwardAbort, { once: true })
  try {
    const response = await fetch(url, { headers: { Accept: 'application/json' }, signal: controller.signal })
    if (!response.ok) return null
    const body: unknown = await response.json()
    // One location comes back as an object, several as a list in request order.
    const locations = Array.isArray(body) ? body : [body]
    return locations.every(isObject) ? locations.map(keepForecast) : null
  } catch (error) {
    if (signal?.aborted) throw signal.reason ?? error
    return null // timed out, offline, or not JSON
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', forwardAbort)
  }
}

/** Only what the backend reads, so the analysis request stays small. */
function keepForecast(location: Record<string, unknown>): OpenMeteoLocation {
  return {
    utc_offset_seconds: location.utc_offset_seconds,
    hourly_units: location.hourly_units,
    hourly: location.hourly,
  }
}

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
