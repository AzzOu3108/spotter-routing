import { afterEach, describe, expect, it, vi } from 'vitest'
import { deferred, jsonResponse, stubFetch, untilAborted } from '../test/api'
import type { WeatherPlan } from '../types/api'
import { FORECAST_TIMEOUT_MS, fetchPlannedForecasts } from './openMeteo'

const URL_ = 'https://api.open-meteo.com/v1/forecast'
const A = { lat: 41.9, lon: -87.6 }
const B = { lat: 41, lon: -95 }
const C = { lat: 39.7, lon: -105 }

function request(cells: { lat: number; lon: number }[]) {
  return {
    cells,
    params: {
      latitude: cells.map((c) => c.lat).join(','),
      longitude: cells.map((c) => c.lon).join(','),
      hourly: 'wind_speed_10m,rain',
    },
  }
}

const PLAN: WeatherPlan = { url: URL_, requests: [request([A, B]), request([C])] }

/** One Open-Meteo location, with the fields the backend does not read. */
function location(wind: number) {
  return {
    latitude: 1,
    longitude: 2,
    elevation: 180,
    generationtime_ms: 0.5,
    utc_offset_seconds: 0,
    hourly_units: { wind_speed_10m: 'mp/h' },
    hourly: { time: ['2026-12-08T15:00'], wind_speed_10m: [wind] },
  }
}

function forecast(wind: number) {
  return {
    utc_offset_seconds: 0,
    hourly_units: { wind_speed_10m: 'mp/h' },
    hourly: { time: ['2026-12-08T15:00'], wind_speed_10m: [wind] },
  }
}

/** Answers by the request's latitude list. */
function openMeteo(answers: Record<string, () => Response | Promise<Response>>) {
  return stubFetch((url) => {
    const answer = answers[url.searchParams.get('latitude')!]
    if (answer === undefined) throw new Error(`unexpected request ${url.toString()}`)
    return answer()
  })
}

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('fetchPlannedForecasts', () => {
  it('makes every planned request and pairs each cell with its answer', async () => {
    const fetchMock = openMeteo({
      '41.9,41': () => jsonResponse(200, [location(10), location(20)]),
      '39.7': () => jsonResponse(200, location(30)), // one location comes back as an object
    })

    const forecasts = await fetchPlannedForecasts(PLAN)

    expect(forecasts).toEqual([
      { ...A, forecast: forecast(10) },
      { ...B, forecast: forecast(20) },
      { ...C, forecast: forecast(30) },
    ])
    expect(fetchMock).toHaveBeenCalledTimes(2)
    const [first] = fetchMock.mock.calls[0]!
    expect(first).toBe(`${URL_}?latitude=41.9%2C41&longitude=-87.6%2C-95&hourly=wind_speed_10m%2Crain`)
  })

  it('sends the requests at the same time', async () => {
    const slow = deferred<Response>()
    const fetchMock = openMeteo({ '41.9,41': () => slow.promise, '39.7': () => jsonResponse(200, location(30)) })

    const pending = fetchPlannedForecasts(PLAN)
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2))
    slow.resolve(jsonResponse(200, [location(10), location(20)]))

    expect(await pending).toHaveLength(3)
  })

  it.each([
    ['refused (429)', () => jsonResponse(429, { error: true, reason: 'Too many requests' })],
    ['a server error', () => jsonResponse(502, location(30))],
    ['a location that is not an object', () => jsonResponse(200, 'x')],
    ['a body that is not JSON', () => new Response('<html>busy</html>', { status: 200 })],
    ['a network failure', () => Promise.reject(new TypeError('Failed to fetch'))],
  ])('skips a request that ends in %s and keeps the others', async (_name, answer) => {
    openMeteo({ '41.9,41': () => jsonResponse(200, [location(10), location(20)]), '39.7': answer })

    expect(await fetchPlannedForecasts(PLAN)).toEqual([
      { ...A, forecast: forecast(10) },
      { ...B, forecast: forecast(20) },
    ])
  })

  it.each([
    ['too few locations', [location(10)]],
    ['too many locations', [location(10), location(20), location(30)]],
    ['a location that is not an object', [location(10), 'x']],
  ])('skips an answer with %s', async (_name, body) => {
    openMeteo({ '41.9,41': () => jsonResponse(200, body), '39.7': () => jsonResponse(200, location(30)) })

    expect(await fetchPlannedForecasts(PLAN)).toEqual([{ ...C, forecast: forecast(30) }])
  })

  it('gives up on a request after the timeout', async () => {
    vi.useFakeTimers()
    const fetchMock = openMeteo({ '41.9,41': () => jsonResponse(200, [location(10), location(20)]) })
    fetchMock.mockImplementationOnce(async (_input, init) => untilAborted(init ?? {}))

    const pending = fetchPlannedForecasts({ url: URL_, requests: [request([A, B])] })
    await vi.advanceTimersByTimeAsync(FORECAST_TIMEOUT_MS - 1)
    expect(fetchMock.mock.calls[0]![1]!.signal!.aborted).toBe(false)
    await vi.advanceTimersByTimeAsync(1)

    expect(await pending).toEqual([])
    expect(FORECAST_TIMEOUT_MS).toBe(20_000)
    expect(vi.getTimerCount()).toBe(0)
  })

  it('stops every request when the analysis is cancelled', async () => {
    const fetchMock = stubFetch((_url, init) => untilAborted(init))
    const controller = new AbortController()

    const pending = fetchPlannedForecasts(PLAN, controller.signal)
    controller.abort()

    await expect(pending).rejects.toMatchObject({ name: 'AbortError' })
    expect(fetchMock.mock.calls.map(([, init]) => init!.signal!.aborted)).toEqual([true, true])
  })

  it('makes no request when the analysis was already cancelled', async () => {
    const fetchMock = stubFetch(() => jsonResponse(200, location(1)))
    const controller = new AbortController()
    controller.abort()

    await expect(fetchPlannedForecasts(PLAN, controller.signal)).rejects.toMatchObject({ name: 'AbortError' })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('makes no request for an empty plan', async () => {
    const fetchMock = stubFetch(() => jsonResponse(200, {}))

    expect(await fetchPlannedForecasts({ url: URL_, requests: [] })).toEqual([])
    expect(fetchMock).not.toHaveBeenCalled()
  })
})
