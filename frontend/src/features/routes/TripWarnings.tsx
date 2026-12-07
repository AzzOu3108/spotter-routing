import type { Warning } from '../../types/api'
import { ALL_ROUTES_UNSAFE } from './RecommendationBanner'

const SEVERITY: Record<Warning['severity'], { order: number; text: string; className: string }> = {
  danger: { order: 0, text: 'Danger', className: 'bg-red-50 text-red-900 ring-red-200' },
  warning: { order: 1, text: 'Warning', className: 'bg-amber-50 text-amber-950 ring-amber-200' },
  info: { order: 2, text: 'Note', className: 'bg-slate-50 text-slate-700 ring-slate-200' },
}

/**
 * The backend's warnings, most serious first, in its own words. The severity is
 * written out, not only coloured. "Every route is unsafe" is left to the banner.
 */
export function TripWarnings({ warnings }: { warnings: readonly Warning[] }) {
  const shown = warnings
    .filter((warning) => warning.code !== ALL_ROUTES_UNSAFE)
    .sort((a, b) => SEVERITY[a.severity].order - SEVERITY[b.severity].order)
  if (shown.length === 0) return null

  return (
    <ul aria-label="Warnings" className="flex flex-col gap-2 text-sm">
      {shown.map((warning) => (
        <li key={warning.code} className={`rounded-md px-3 py-2 ring-1 ${SEVERITY[warning.severity].className}`}>
          <span className="font-semibold">{SEVERITY[warning.severity].text}: </span>
          {warning.message}
        </li>
      ))}
    </ul>
  )
}
