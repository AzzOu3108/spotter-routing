import { useCallback, useEffect, useRef, useState } from 'react'
import { analyzeTrip } from '../../api/trips'
import type { AnalyzeTripRequest, AnalyzeTripResponse } from '../../types/api'

/**
 * What the user sees while the analysis runs. The backend answers in one response and
 * does not report its progress, so these stages are an estimate timed on the client:
 * each starts after a fixed delay, and the last one stays until the answer arrives.
 */
export const ANALYSIS_STAGES = [
  { label: 'Finding routes…', startsAfterMs: 0 },
  { label: 'Fetching forecasts…', startsAfterMs: 1_200 },
  { label: 'Scoring risk…', startsAfterMs: 2_800 },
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
  const current = useRef<{ controller: AbortController; timers: number[] } | null>(null)

  const stop = useCallback(() => {
    if (current.current === null) return
    current.current.timers.forEach((timer) => clearTimeout(timer))
    current.current.controller.abort()
    current.current = null
  }, [])

  useEffect(() => stop, [stop])

  const run = useCallback(
    async (request: AnalyzeTripRequest): Promise<AnalysisOutcome> => {
      stop()
      const controller = new AbortController()
      const timers = ANALYSIS_STAGES.slice(1).map((stage, index) =>
        window.setTimeout(() => setState({ status: 'running', stage: index + 1 }), stage.startsAfterMs),
      )
      const mine = { controller, timers }
      current.current = mine
      setState({ status: 'running', stage: 0 })

      try {
        const result = await analyzeTrip(request, controller.signal)
        if (current.current !== mine) return { status: 'replaced' }
        setState({ status: 'success', result })
        return { status: 'success' }
      } catch (error) {
        if (current.current !== mine) return { status: 'replaced' }
        setState({ status: 'failed', error })
        return { status: 'failed', error }
      } finally {
        if (current.current === mine) {
          timers.forEach((timer) => clearTimeout(timer))
          current.current = null
        }
      }
    },
    [stop],
  )

  return { state, run }
}
