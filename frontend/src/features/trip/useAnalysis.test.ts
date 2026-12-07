import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from '../../api/client'
import { callsTo, deferred, jsonResponse, stubFetch, untilAborted } from '../../test/api'
import type { AnalyzeTripRequest } from '../../types/api'
import { useAnalysis } from './useAnalysis'

const REQUEST: AnalyzeTripRequest = {
  origin: { label: 'Denver, CO', lat: 39.7392, lon: -104.9903 },
  destination: { label: 'Chicago, IL', lat: 41.8781, lon: -87.6298 },
  departure_time: '2026-12-08T08:00:00-07:00',
  load_weight_lb: 35000,
  checkpoint_interval_miles: 25,
}
const RESULT = { recommendation: { label: 'Route 1' }, routes: [{}] }

beforeEach(() => vi.useFakeTimers())
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('useAnalysis', () => {
  it('shows the estimated stages until the answer arrives', async () => {
    const answer = deferred<Response>()
    const fetchMock = stubFetch(() => answer.promise)
    const { result } = renderHook(() => useAnalysis())
    expect(result.current.state).toEqual({ status: 'idle' })

    let outcome: Promise<unknown> = Promise.resolve()
    act(() => {
      outcome = result.current.run(REQUEST)
    })
    expect(result.current.state).toEqual({ status: 'running', stage: 0 })
    expect(JSON.parse(callsTo(fetchMock, '/api/trips/analyze/')[0]!.init.body as string)).toEqual(REQUEST)

    act(() => vi.advanceTimersByTime(1_199))
    expect(result.current.state).toEqual({ status: 'running', stage: 0 })
    act(() => vi.advanceTimersByTime(1))
    expect(result.current.state).toEqual({ status: 'running', stage: 1 })
    act(() => vi.advanceTimersByTime(1_600))
    expect(result.current.state).toEqual({ status: 'running', stage: 2 })
    act(() => vi.advanceTimersByTime(30_000))
    expect(result.current.state).toEqual({ status: 'running', stage: 2 })

    await act(async () => {
      answer.resolve(jsonResponse(200, RESULT))
      await outcome
    })
    expect(result.current.state).toEqual({ status: 'success', result: RESULT })
    await expect(outcome).resolves.toEqual({ status: 'success' })
  })

  it('reports a failed analysis and stops the stage timers', async () => {
    stubFetch(() => jsonResponse(503, { error: { code: 'provider_unavailable', message: 'Try again later' } }))
    const { result } = renderHook(() => useAnalysis())

    let outcome: unknown
    await act(async () => {
      outcome = await result.current.run(REQUEST)
    })

    expect(outcome).toEqual({ status: 'failed', error: expect.any(ApiError) })
    expect(result.current.state).toMatchObject({ status: 'failed', error: { code: 'provider_unavailable' } })
    act(() => vi.advanceTimersByTime(5_000))
    expect(result.current.state.status).toBe('failed')
    expect(vi.getTimerCount()).toBe(0)
  })

  it('cancels the analysis still running when a new one starts', async () => {
    const second = deferred<Response>()
    const fetchMock = stubFetch((_url, init) => (fetchMock.mock.calls.length === 1 ? untilAborted(init) : second.promise))
    const { result } = renderHook(() => useAnalysis())

    let first: Promise<unknown> = Promise.resolve()
    act(() => {
      first = result.current.run(REQUEST)
    })
    let latest: Promise<unknown> = Promise.resolve()
    act(() => {
      latest = result.current.run({ ...REQUEST, checkpoint_interval_miles: 50 })
    })

    const [firstCall] = callsTo(fetchMock, '/api/trips/analyze/')
    expect(firstCall!.init.signal?.aborted).toBe(true)
    await expect(first).resolves.toEqual({ status: 'replaced' })
    expect(result.current.state).toEqual({ status: 'running', stage: 0 })

    await act(async () => {
      second.resolve(jsonResponse(200, RESULT))
      await latest
    })
    expect(result.current.state).toEqual({ status: 'success', result: RESULT })
  })

  it('ignores an answer that arrives after a newer analysis started', async () => {
    const first = deferred<Response>()
    const second = deferred<Response>()
    // This fetch ignores the abort, like a response already on its way.
    const fetchMock = stubFetch(() => (fetchMock.mock.calls.length === 1 ? first.promise : second.promise))
    const { result } = renderHook(() => useAnalysis())

    let old: Promise<unknown> = Promise.resolve()
    act(() => {
      old = result.current.run(REQUEST)
    })
    act(() => {
      void result.current.run({ ...REQUEST, load_weight_lb: 1 })
    })
    await act(async () => {
      first.resolve(jsonResponse(200, { recommendation: { label: 'Old' }, routes: [] }))
      await old
    })

    await expect(old).resolves.toEqual({ status: 'replaced' })
    expect(result.current.state).toEqual({ status: 'running', stage: 0 })
  })

  it('cancels the request when the page unmounts', async () => {
    const fetchMock = stubFetch((_url, init) => untilAborted(init))
    const { result, unmount } = renderHook(() => useAnalysis())
    act(() => {
      void result.current.run(REQUEST)
    })

    unmount()

    expect(callsTo(fetchMock, '/api/trips/analyze/')[0]!.init.signal?.aborted).toBe(true)
    // The stage timers stop at once; the client's timeout once the aborted fetch settles.
    await act(async () => {})
    expect(vi.getTimerCount()).toBe(0)
  })
})
