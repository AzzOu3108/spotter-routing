import { renderHook } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { FORECAST_HOURS, createForecastHour, useForecastHour } from './forecastHour'

describe('forecast hour', () => {
  it('starts at departure and tells listeners about each change', () => {
    const hour = createForecastHour()
    const listener = vi.fn()
    hour.subscribe(listener)

    expect(hour.get()).toBe(0)
    hour.set(6)
    expect(hour.get()).toBe(6)
    expect(listener).toHaveBeenCalledTimes(1)
  })

  it('stays quiet when the hour does not change', () => {
    const hour = createForecastHour()
    const listener = vi.fn()
    hour.subscribe(listener)

    hour.set(0)

    expect(listener).not.toHaveBeenCalled()
  })

  it('stops telling a listener that unsubscribed', () => {
    const hour = createForecastHour()
    const listener = vi.fn()
    const unsubscribe = hour.subscribe(listener)

    unsubscribe()
    hour.set(1)

    expect(listener).not.toHaveBeenCalled()
  })

  it.each([-1, FORECAST_HOURS + 1, 2.5, Number.NaN])('refuses hour %d', (value) => {
    const hour = createForecastHour()
    expect(() => hour.set(value)).toThrow(RangeError)
    expect(hour.get()).toBe(0)
  })

  it('accepts the last hour, +48 h', () => {
    const hour = createForecastHour()
    hour.set(FORECAST_HOURS)
    expect(hour.get()).toBe(48)
  })
})

describe('useForecastHour', () => {
  it('keeps one store per analysis, and a fresh one at departure for a new analysis', () => {
    const first = {}
    const { result, rerender } = renderHook(({ analysis }) => useForecastHour(analysis), {
      initialProps: { analysis: first as unknown },
    })
    const store = result.current
    store.set(10)

    rerender({ analysis: first })
    expect(result.current).toBe(store)

    rerender({ analysis: {} })
    expect(result.current).not.toBe(store)
    expect(result.current.get()).toBe(0)
  })
})
