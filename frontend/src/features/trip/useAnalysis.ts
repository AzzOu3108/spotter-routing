import { useCallback, useEffect, useRef, useState } from 'react'
import { fetchPlannedForecasts } from '../../api/openMeteo'
import { analyzeTrip, requestWeatherPlan } from '../../api/trips'
import type { AnalyzeTripRequest, AnalyzeTripResponse } from '../../types/api'

/**
 * What the user sees while the analysis runs. Each stage is one real step (DEV-35):
 * the backend finds the routes and plans the weather cells, the browser fetches the
 * forecasts from Open-Meteo, then the backend scores the routes.
 */
export const ANALYSIS_STAGES = [
  { label: 'Finding routes…' },
  { label: 'Fetching forecasts…' },
  { label: 'Scoring risk…' },
] as const

export type AnalysisState =
  | { status: 'idle' }
  | { status: 'running'; stage: number }
  | { status: 'success'; result: AnalyzeTripResponse }
  | { status: 'failed'; error: unknown }

/** How a run ended: the caller decides how to show a failure. */
export type AnalysisOutcome =
  | { status: 'success' }
  | { status: 'failed'; error: unknown }
  | { status: 'replaced' }

export interface Analysis {
  state: AnalysisState
  run: (request: AnalyzeTripRequest) => Promise<AnalysisOutcome>
}

/** Runs trip analyses one at a time: a new run cancels the one still in flight. */
export function useAnalysis(): Analysis {
  const [state, setState] = useState<AnalysisState>({ status: 'idle' })
  const current = useRef<AbortController | null>(null)

  const stop = useCallback(() => {
    current.current?.abort()
    current.current = null
  }, [])

  useEffect(() => stop, [stop])

  const run = useCallback(
    async (request: AnalyzeTripRequest): Promise<AnalysisOutcome> => {
      stop()
      const mine = new AbortController()
      current.current = mine
      const isMine = () => current.current === mine
      const stage = (index: number) => {
        if (isMine()) setState({ status: 'running', stage: index })
      }

      try {
        stage(0)
        const plan = await requestWeatherPlan(request, mine.signal)
        stage(1)
        const forecasts = await fetchPlannedForecasts(plan, mine.signal)
        stage(2)
        const result = await analyzeTrip({ ...request, weather_forecasts: forecasts }, mine.signal)
        if (!isMine()) return { status: 'replaced' }
        setState({ status: 'success', result })
        return { status: 'success' }
      } catch (error) {
        if (!isMine()) return { status: 'replaced' }
        setState({ status: 'failed', error })
        return { status: 'failed', error }
      } finally {
        if (isMine()) current.current = null
      }
    },
    [stop],
  )

  return { state, run }
}
