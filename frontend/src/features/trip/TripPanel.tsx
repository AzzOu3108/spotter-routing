import type { ReactNode } from 'react'
import { TripForm } from './TripForm'
import type { Analysis } from './useAnalysis'
import { useApiStatus } from './useApiStatus'

interface TripPanelProps {
  analysis: Analysis
  /** Shown under the form: the results, composed by the page that owns the selection. */
  children?: ReactNode
}

/** Side panel: the trip form, then the results. */
export function TripPanel({ analysis, children }: TripPanelProps) {
  const status = useApiStatus()

  return (
    // relative: screen-reader-only text (absolutely positioned) stays inside this scrolling
    // panel; otherwise it is placed against the page and makes the whole page scroll.
    <aside className="relative flex h-full flex-col gap-4 overflow-y-auto border-slate-200 bg-white p-5 md:border-r">
      <header>
        <h1 className="text-lg font-semibold text-slate-900">Weather-Aware Truck Routing</h1>
        <p className="mt-1 text-sm text-slate-600">
          Compare truck routes by the weather the driver will meet on the way.
        </p>
      </header>

      <TripForm analysis={analysis} />

      {children}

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
