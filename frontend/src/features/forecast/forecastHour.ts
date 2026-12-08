/**
 * The forecast slider's hour, shared outside React state.
 *
 * The slider writes it; the slider panel reads it with `useSyncExternalStore`, and the
 * map subscribes to it and restyles itself. Because the hour is not React state of a
 * common parent, moving the slider re-renders only the panel, never the map (DEV-24).
 */
import { useState } from 'react'

/** Hours after departure covered by the corridor forecast and the truck positions. */
export const FORECAST_HOURS = 48

export interface ForecastHour {
  get(): number
  /** Whole hours from 0 to FORECAST_HOURS; listeners hear only real changes. */
  set(hour: number): void
  subscribe(listener: () => void): () => void
}

export function createForecastHour(): ForecastHour {
  let current = 0
  const listeners = new Set<() => void>()
  return {
    get: () => current,
    set(hour) {
      if (!Number.isInteger(hour) || hour < 0 || hour > FORECAST_HOURS) {
        throw new RangeError(`Forecast hour must be a whole number from 0 to ${FORECAST_HOURS}, got ${hour}`)
      }
      if (hour === current) return
      current = hour
      for (const listener of listeners) listener()
    },
    subscribe(listener) {
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
      }
    },
  }
}

/**
 * One store per analysis: a new `result` gets a new store, back at departure (+0 h).
 * Kept in state, not `useMemo`, because React may drop a memo and that would reset
 * the slider.
 */
export function useForecastHour(result: unknown): ForecastHour {
  const [current, setCurrent] = useState(() => ({ result, store: createForecastHour() }))
  if (current.result === result) return current.store
  // Adjusting state while rendering, as React documents for a changed prop.
  const next = { result, store: createForecastHour() }
  setCurrent(next)
  return next.store
}
