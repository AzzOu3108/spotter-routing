import { type KeyboardEvent, type Ref, useId, useState } from 'react'
import { WIDE_SCREEN, useMediaQuery } from '../../lib/useMediaQuery'
import type { AnalyzeTripResponse } from '../../types/api'
import { RISK_LEVELS, RISK_STYLES, routeColor } from './risk'

interface MapLegendProps {
  result: AnalyzeTripResponse
  ref?: Ref<HTMLElement>
}

/**
 * What the colours on the map mean: checkpoint risk levels and the routes. The parent
 * places it over the map. Wide screens show it at once; on a phone it would cover a
 * third of the map, so it waits behind a "Legend" button. Escape closes it again.
 */
export function MapLegend({ result, ref }: MapLegendProps) {
  const wide = useMediaQuery(WIDE_SCREEN, true)
  const [open, setOpen] = useState(false)
  const legendId = useId()

  if (wide) return <Legend result={result} ref={ref} />

  // The legend has nothing to focus, so the focus is on the button and stays there.
  function onKeyDown(event: KeyboardEvent<HTMLElement>) {
    if (event.key === 'Escape' && open) {
      event.preventDefault()
      setOpen(false)
    }
  }

  return (
    // The parent only measures the box, so any element's ref will do.
    <div ref={ref as Ref<HTMLDivElement>} onKeyDown={onKeyDown} className="pointer-events-auto flex w-fit flex-col items-start gap-2">
      <Legend result={result} id={legendId} hidden={!open} />
      <button
        type="button"
        aria-expanded={open}
        aria-controls={legendId}
        onClick={() => setOpen((shown) => !shown)}
        className="rounded-md bg-white/95 px-3 py-1.5 text-xs font-medium text-slate-800 shadow ring-1 ring-slate-300 hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-sky-500 focus-visible:outline-none"
      >
        Legend
      </button>
    </div>
  )
}

function Legend({ result, ref, id, hidden }: MapLegendProps & { id?: string; hidden?: boolean }) {
  return (
    <section
      ref={ref}
      id={id}
      hidden={hidden}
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
