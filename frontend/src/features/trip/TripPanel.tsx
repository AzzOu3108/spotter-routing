import type { AnalyzeTripResponse } from '../../types/api'
import { TripForm } from './TripForm'
import type { Analysis } from './useAnalysis'
import { useApiStatus } from './useApiStatus'

/** Side panel: the trip form, then the result. */
export function TripPanel({ analysis }: { analysis: Analysis }) {
  const status = useApiStatus()

  return (
    <aside className="flex h-full flex-col gap-4 overflow-y-auto border-slate-200 bg-white p-5 md:border-r">
      <header>
        <h1 className="text-lg font-semibold text-slate-900">Weather-Aware Truck Routing</h1>
        <p className="mt-1 text-sm text-slate-600">
          Compare truck routes by the weather the driver will meet on the way.
        </p>
      </header>

      <TripForm analysis={analysis} />

      {analysis.state.status === 'success' && <AnalysisSummary result={analysis.state.result} />}

      <footer className="mt-auto text-xs text-slate-500" aria-live="polite">
        {status === 'checking' && 'Connecting to the server…'}
        {status === 'online' && (
          <span className="inline-flex items-center gap-1.5">
            <span aria-hidden className="size-2 rounded-full bg-emerald-500" /> Server connected
          </span>
        )}
        {status === 'offline' && (
          <span className="inline-flex items-center gap-1.5 text-red-700">
            <span aria-hidden className="size-2 rounded-full bg-red-500" /> Server unreachable; try
            again later
          </span>
        )}
      </footer>
    </aside>
  )
}

/** A short result line; the route cards and the map layers come in later issues. */
function AnalysisSummary({ result }: { result: AnalyzeTripResponse }) {
  const count = result.routes.length
  return (
    <section
      aria-label="Analysis result"
      className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-950"
    >
      <p className="font-medium">
        {count} route {count === 1 ? 'option' : 'options'} compared. Recommended: {result.recommendation.label}.
      </p>
      <p className="mt-1 text-emerald-900">{result.recommendation.reason}</p>
    </section>
  )
}
