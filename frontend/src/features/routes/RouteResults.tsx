import { useEffect, useRef } from 'react'
import type { AnalyzeTripResponse } from '../../types/api'
import type { AnalysisState } from '../trip/useAnalysis'
import { HowRankingWorks } from './HowRankingWorks'
import { RecommendationBanner } from './RecommendationBanner'
import { RouteCards } from './RouteCards'
import { TripWarnings } from './TripWarnings'

interface RouteResultsProps {
  status: AnalysisState['status']
  result: AnalyzeTripResponse | null
  selectedRouteId: string | null
  onSelectRoute: (routeId: string) => void
}

/**
 * The side panel's results: the recommendation, the warnings, the route cards and
 * how the ranking works. Progress and errors are shown by the form above.
 */
export function RouteResults({ status, result, selectedRouteId, onSelectRoute }: RouteResultsProps) {
  const banner = useRef<HTMLElement>(null)

  // A new result is shown from the banner down. On a phone the form fills the panel,
  // so without this the result would be out of sight. Without a result there is no
  // banner, so nothing scrolls.
  useEffect(() => {
    const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false
    banner.current?.scrollIntoView?.({ block: 'start', behavior: reduceMotion ? 'auto' : 'smooth' })
  }, [result])

  return (
    <>
      {/* Always present, so screen readers announce when its text changes. */}
      <p role="status" className="sr-only">
        {result !== null && announcement(result)}
      </p>

      {status === 'idle' && (
        <p className="rounded-lg border border-dashed border-slate-300 p-3 text-sm text-slate-600">
          Pick an origin and a destination, then compare routes. Up to three routes are ranked here by the weather
          risk along the way.
        </p>
      )}

      {result !== null && (
        <section aria-label="Analysis result" className="flex flex-col gap-3">
          <RecommendationBanner ref={banner} result={result} />
          <TripWarnings warnings={result.warnings} />
          <RouteCards routes={result.routes} selectedRouteId={selectedRouteId} onSelectRoute={onSelectRoute} />
          <HowRankingWorks />
        </section>
      )}
    </>
  )
}

function announcement(result: AnalyzeTripResponse): string {
  const count = result.routes.length
  return `${count} route ${count === 1 ? 'option' : 'options'} compared. Recommended: ${result.recommendation.label}.`
}
