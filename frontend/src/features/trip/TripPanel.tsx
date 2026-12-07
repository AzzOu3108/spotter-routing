import { useApiStatus } from './useApiStatus'

/** Side panel. The trip form and results arrive in the next issues. */
export function TripPanel() {
  const status = useApiStatus()

  return (
    <aside className="flex h-full flex-col gap-4 overflow-y-auto border-slate-200 bg-white p-5 md:border-r">
      <header>
        <h1 className="text-lg font-semibold text-slate-900">Weather-Aware Truck Routing</h1>
        <p className="mt-1 text-sm text-slate-600">
          Compare truck routes by the weather the driver will meet on the way.
        </p>
      </header>

      <section
        aria-label="Trip details"
        className="rounded-lg border border-dashed border-slate-300 p-4 text-sm text-slate-500"
      >
        The trip form will appear here.
      </section>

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
