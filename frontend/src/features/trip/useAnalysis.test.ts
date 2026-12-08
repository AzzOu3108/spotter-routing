import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../api/client'
import { type FetchHandler, callsTo, deferred, jsonResponse, stubFetch, untilAborted } from '../../test/api'
import type { AnalyzeTripRequest, WeatherPlan } from '../../types/api'
import { useAnalysis } from './useAnalysis'

const REQUEST: AnalyzeTripRequest = {
  origin: { label: 'Denver, CO', lat: 39.7392, lon: -104.9903 },
  destination: { label: 'Chicago, IL', lat: 41.8781, lon: -87.6298 },
  departure_time: '2026-12-08T08:00:00-07:00',
  load_weight_lb: 35000,
  checkpoint_interval_miles: 25,
  include_rest_breaks: false,
}
const RESULT = { recommendation: { label: 'Route 1' }, routes: [{}] }
const OPEN_METEO = 'https://api.open-meteo.com/v1/forecast'
const PLAN: WeatherPlan = {
  url: OPEN_METEO,
  requests: [{ cells: [{ lat: 39.7, lon: -105 }], params: { latitude: '39.7', longitude: '-105.0' } }],
}
const LOCATION = { utc_offset_seconds: 0, hourly_units: { time: 'iso8601' }, hourly: { time: [] } }

/** The backend's two endpoints and Open-Meteo, each answered by its own handler. */
function services(handlers: { plan?: FetchHandler; weather?: FetchHandler; analyze?: FetchHandler }) {
  return stubFetch((url, init) => {
    if (url.pathname === '/api/trips/weather-plan/') return (handlers.plan ?? (() => jsonResponse(200, PLAN)))(url, init)
    if (url.origin === new URL(OPEN_METEO).origin) {
      return (handlers.weather ?? (() => jsonResponse(200, LOCATION)))(url, init)
    }
    if (url.pathname === '/api/trips/analyze/') return (handlers.analyze ?? (() => jsonResponse(200, RESULT)))(url, init)
    throw new Error(`unexpected request ${url.toString()}`)
  })
}

function bodyOf(call: { init: RequestInit } | undefined): unknown {
  return JSON.parse(call!.init.body as string)
}

afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('useAnalysis', () => {
  it('plans, fetches the forecasts in the browser, then analyzes, one stage per step', async () => {
    const planned = deferred<Response>()
    const weather = deferred<Response>()
    const answer = deferred<Response>()
    const fetchMock = services({
      plan: () => planned.promise,
      weather: () => weather.promise,
      analyze: () => answer.promise,
    })
    const { result } = renderHook(() => useAnalysis())
    expect(result.current.state).toEqual({ status: 'idle' })

    let outcome: Promise<unknown> = Promise.resolve()
    act(() => {
      outcome = result.current.run(REQUEST)
    })
    expect(result.current.state).toEqual({ status: 'running', stage: 0 })
    expect(bodyOf(callsTo(fetchMock, '/api/trips/weather-plan/')[0])).toEqual(REQUEST)

    await act(async () => planned.resolve(jsonResponse(200, PLAN)))
    expect(result.current.state).toEqual({ status: 'running', stage: 1 })
    const [weatherCall] = callsTo(fetchMock, '/v1/forecast')
    expect(weatherCall!.url.toString()).toBe(`${OPEN_METEO}?latitude=39.7&longitude=-105.0`)

    await act(async () => weather.resolve(jsonResponse(200, { ...LOCATION, elevation: 1600 })))
    expect(result.current.state).toEqual({ status: 'running', stage: 2 })
    expect(bodyOf(callsTo(fetchMock, '/api/trips/analyze/')[0])).toEqual({
      ...REQUEST,
      weather_forecasts: [{ lat: 39.7, lon: -105, forecast: LOCATION }],
    })

    await act(async () => {
      answer.resolve(jsonResponse(200, RESULT))
      await outcome
    })
    expect(result.current.state).toEqual({ status: 'success', result: RESULT })
    await expect(outcome).resolves.toEqual({ status: 'success' })
  })

  it('still analyzes when Open-Meteo refuses the browser, leaving the weather to the backend', async () => {
    const fetchMock = services({ weather: () => jsonResponse(429, { error: true }) })
    const { result } = renderHook(() => useAnalysis())

    await act(async () => {
      await result.current.run(REQUEST)
    })

    expect(bodyOf(callsTo(fetchMock, '/api/trips/analyze/')[0])).toEqual({ ...REQUEST, weather_forecasts: [] })
    expect(result.current.state).toEqual({ status: 'success', result: RESULT })
  })

  it('reports a failed plan without fetching weather or analyzing', async () => {
    const fetchMock = services({
      plan: () =>
        jsonResponse(400, {
          error: { code: 'invalid_request', message: 'Bad load', fields: { load_weight_lb: ['Bad load'] } },
        }),
    })
    const { result } = renderHook(() => useAnalysis())

    let outcome: unknown
    await act(async () => {
      outcome = await result.current.run(REQUEST)
    })

    expect(outcome).toEqual({ status: 'failed', error: expect.any(ApiError) })
    expect(result.current.state).toMatchObject({ status: 'failed', error: { fields: { load_weight_lb: ['Bad load'] } } })
    expect(callsTo(fetchMock, '/v1/forecast')).toHaveLength(0)
    expect(callsTo(fetchMock, '/api/trips/analyze/')).toHaveLength(0)
  })

  it('reports a failed analysis', async () => {
    services({ analyze: () => jsonResponse(503, { error: { code: 'provider_unavailable', message: 'Try again later' } }) })
    const { result } = renderHook(() => useAnalysis())

    let outcome: unknown
    await act(async () => {
      outcome = await result.current.run(REQUEST)
    })

    expect(outcome).toEqual({ status: 'failed', error: expect.any(ApiError) })
    expect(result.current.state).toMatchObject({ status: 'failed', error: { code: 'provider_unavailable' } })
  })

  it('cancels the analysis still running when a new one starts', async () => {
    const second = deferred<Response>()
    let plans = 0
    const fetchMock = services({ plan: (_url, init) => (++plans === 1 ? untilAborted(init) : second.promise) })
    const { result } = renderHook(() => useAnalysis())

    let first: Promise<unknown> = Promise.resolve()
    act(() => {
      first = result.current.run(REQUEST)
    })
    let latest: Promise<unknown> = Promise.resolve()
    act(() => {
      latest = result.current.run({ ...REQUEST, checkpoint_interval_miles: 50 })
    })

    const [firstCall] = callsTo(fetchMock, '/api/trips/weather-plan/')
    expect(firstCall!.init.signal?.aborted).toBe(true)
    await expect(first).resolves.toEqual({ status: 'replaced' })
    expect(result.current.state).toEqual({ status: 'running', stage: 0 })

    await act(async () => {
      second.resolve(jsonResponse(200, PLAN))
      await latest
    })
    expect(result.current.state).toEqual({ status: 'success', result: RESULT })
    expect(callsTo(fetchMock, '/api/trips/analyze/')).toHaveLength(1)
  })

  it('cancels the browser forecast requests when a new analysis starts', async () => {
    let weatherCalls = 0
    const fetchMock = services({
      weather: (_url, init) => (++weatherCalls === 1 ? untilAborted(init) : jsonResponse(200, LOCATION)),
    })
    const { result } = renderHook(() => useAnalysis())

    let first: Promise<unknown> = Promise.resolve()
    act(() => {
      first = result.current.run(REQUEST)
    })
    await vi.waitFor(() => expect(callsTo(fetchMock, '/v1/forecast')).toHaveLength(1))
    await act(async () => {
      await result.current.run(REQUEST)
    })

    expect(callsTo(fetchMock, '/v1/forecast')[0]!.init.signal?.aborted).toBe(true)
    await expect(first).resolves.toEqual({ status: 'replaced' })
    expect(callsTo(fetchMock, '/api/trips/analyze/')).toHaveLength(1)
  })

  it('ignores an answer that arrives after a newer analysis started', async () => {
    const first = deferred<Response>()
    let plans = 0
    // This fetch ignores the abort, like a response already on its way.
    const fetchMock = services({ plan: () => (++plans === 1 ? first.promise : new Promise<Response>(() => {})) })
    const { result } = renderHook(() => useAnalysis())

    let old: Promise<unknown> = Promise.resolve()
    act(() => {
      old = result.current.run(REQUEST)
    })
    act(() => {
      void result.current.run({ ...REQUEST, load_weight_lb: 1 })
    })
    await act(async () => {
      first.resolve(jsonResponse(200, PLAN))
      await old
    })

    await expect(old).resolves.toEqual({ status: 'replaced' })
    expect(result.current.state).toEqual({ status: 'running', stage: 0 })
    expect(callsTo(fetchMock, '/v1/forecast')).toHaveLength(0)
  })

  it('cancels the request when the page unmounts', async () => {
    vi.useFakeTimers()
    const fetchMock = services({ plan: (_url, init) => untilAborted(init) })
    const { result, unmount } = renderHook(() => useAnalysis())
    act(() => {
      void result.current.run(REQUEST)
    })

    unmount()

    expect(callsTo(fetchMock, '/api/trips/weather-plan/')[0]!.init.signal?.aborted).toBe(true)
    // The client's timeout stops once the aborted fetch settles.
    await act(async () => {})
    expect(vi.getTimerCount()).toBe(0)
  })
})
