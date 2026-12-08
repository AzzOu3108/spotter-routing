import type { Ref } from 'react'
import type { AnalyzeTripResponse } from '../../types/api'
import { RISK_LEVELS, RISK_STYLES, routeColor } from './risk'

/** What the colours on the map mean: checkpoint risk levels and the routes. The parent places it over the map. */
export function MapLegend({ result, ref }: { result: AnalyzeTripResponse; ref?: Ref<HTMLElement> }) {
  return (
    <section
      ref={ref}
      aria-label="Map legend"
      className="pointer-events-auto w-fit rounded-lg bg-white/95 px-3 py-2 text-xs text-slate-700 shadow ring-1 ring-slate-200"
    >
      <h2 className="font-semibold text-slate-900">Checkpoint risk</h2>
      <ul className="mt-1 grid grid-cols-2 gap-x-4 gap-y-0.5">
        {RISK_LEVELS.map((level) => (
          <li key={level} className="flex items-center gap-1.5">
            <span
              aria-hidden
              className={`size-2.5 rounded-full ${level === 'No Travel' ? 'ring-2 ring-offset-1 ring-[#3b0764]' : ''}`}
              style={{ backgroundColor: RISK_STYLES[level].color }}
            />
            {RISK_STYLES[level].text}
          </li>
        ))}
      </ul>
      <h2 className="mt-2 font-semibold text-slate-900">Routes</h2>
      <ul className="mt-1 flex flex-col gap-0.5">
        {result.routes.map((route, index) => (
          <li key={route.route_id} className="flex items-center gap-1.5">
            <span aria-hidden className="h-1 w-4 rounded-full" style={{ backgroundColor: routeColor(index) }} />
            {route.label}
            {route.recommended && <span className="text-slate-500">(recommended)</span>}
          </li>
        ))}
      </ul>
    </section>
  )
}
