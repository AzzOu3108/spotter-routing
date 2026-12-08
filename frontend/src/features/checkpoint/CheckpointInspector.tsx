import { type KeyboardEvent, type Ref, useEffect, useRef } from 'react'
import { RISK_STYLES, riskText } from '../map/risk'
import type { Checkpoint, RiskLabel, Route } from '../../types/api'
import { formatEta, formatHour, formatMiles, formatRate, formatSpeed } from '../../lib/format'

interface CheckpointInspectorProps {
  route: Route | null
  checkpoint: Checkpoint | null
  /** The origin's IANA zone: times are shown in it. */
  zone: string
  onSelectCheckpoint: (checkpointId: string | null) => void
  /** The open panel, which covers part of the map (the map keeps the checkpoint beside it). */
  panelRef?: Ref<HTMLElement>
}

/**
 * The selected route's checkpoints, one at a time. The checkpoints on the map are drawn
 * on a canvas, so this is also the keyboard way in: "Inspect checkpoints" opens the
 * first one, Previous and Next move along the route, Escape closes.
 */
export function CheckpointInspector({ route, checkpoint, zone, onSelectCheckpoint, panelRef }: CheckpointInspectorProps) {
  const openButton = useRef<HTMLButtonElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const wasOpen = useRef(false)

  const isOpen = route !== null && checkpoint !== null
  useEffect(() => {
    if (isOpen && !wasOpen.current) heading.current?.focus()
    if (!isOpen && wasOpen.current) openButton.current?.focus()
    wasOpen.current = isOpen
  }, [isOpen])

  if (route === null) return null
  if (checkpoint === null) {
    return (
      <button
        ref={openButton}
        type="button"
        onClick={() => onSelectCheckpoint(route.checkpoints[0].checkpoint_id)}
        className="absolute top-3 left-3 z-10 rounded-md bg-white px-3 py-2 text-sm font-medium text-slate-800 shadow ring-1 ring-slate-300 hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-sky-500 focus-visible:outline-none"
      >
        Inspect checkpoints
      </button>
    )
  }

  const index = route.checkpoints.findIndex((candidate) => candidate.checkpoint_id === checkpoint.checkpoint_id)
  const previous = route.checkpoints[index - 1]
  const next = route.checkpoints[index + 1]
  const { weather, risk, forecast_hours: hours } = checkpoint

  function onKeyDown(event: KeyboardEvent<HTMLElement>) {
    if (event.key === 'Escape') {
      event.preventDefault()
      onSelectCheckpoint(null)
    }
  }

  return (
    <section
      ref={panelRef}
      aria-labelledby="checkpoint-heading"
      onKeyDown={onKeyDown}
      className="absolute top-3 left-3 z-20 flex max-h-[calc(100%-1.5rem)] w-[min(20rem,calc(100%-1.5rem))] flex-col overflow-y-auto rounded-lg bg-white text-sm text-slate-800 shadow-lg ring-1 ring-slate-200"
    >
      <header className="flex items-start justify-between gap-2 border-b border-slate-200 px-4 py-3">
        <div>
          <h2 id="checkpoint-heading" ref={heading} tabIndex={-1} className="font-semibold text-slate-900 outline-none">
            Checkpoint {index + 1} of {route.checkpoints.length}
          </h2>
          <p className="text-xs text-slate-500">
            {route.label}
            {checkpoint.is_endpoint && (index === 0 ? ' · Start' : ' · Destination')}
          </p>
        </div>
        <button
          type="button"
          onClick={() => onSelectCheckpoint(null)}
          aria-label="Close checkpoint details"
          className="rounded p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-800 focus-visible:ring-2 focus-visible:ring-sky-500 focus-visible:outline-none"
        >
          <span aria-hidden>✕</span>
        </button>
      </header>

      <div className="flex flex-col gap-3 px-4 py-3">
        <RiskBadge label={risk.overall} />

        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          <dt className="text-slate-500">From start</dt>
          <dd>{formatMiles(checkpoint.distance_from_start_miles)}</dd>
          <dt className="text-slate-500">ETA</dt>
          <dd>{formatEta(checkpoint.eta, zone)}</dd>
        </dl>

        <table className="w-full text-left">
          <caption className="sr-only">Weather at the ETA and its risk</caption>
          <thead className="text-xs text-slate-500">
            <tr>
              <th scope="col" className="pb-1 font-medium">Weather</th>
              <th scope="col" className="pb-1 font-medium">Value</th>
              <th scope="col" className="pb-1 font-medium">Risk</th>
            </tr>
          </thead>
          <tbody>
            <WeatherRow name="Wind" value={formatSpeed(weather.wind_mph)} risk={risk.wind} />
            <WeatherRow name="Rain" value={formatRate(weather.rain_in_hr)} risk={risk.rain} />
            <WeatherRow name="Snow" value={formatRate(weather.snow_in_hr)} risk={risk.snow} />
            <tr>
              <th scope="row" className="py-0.5 font-normal">
                Gusts
              </th>
              <td>{formatSpeed(weather.wind_gusts_mph)}</td>
              <td className="text-xs text-slate-500">Display only</td>
            </tr>
          </tbody>
        </table>

        <div className="rounded-md bg-slate-50 px-3 py-2 text-xs text-slate-600">
          <p className="font-medium text-slate-700">Forecast valid at</p>
          <p>
            Wind: {formatHour(hours.wind, zone)}, the forecast hour nearest the ETA.
          </p>
          <p>
            Rain, snow and gusts: {formatHour(hours.totals, zone)}, the hourly total that covers the ETA.
          </p>
        </div>
      </div>

      <footer className="mt-auto flex justify-between gap-2 border-t border-slate-200 px-4 py-2">
        <button
          type="button"
          disabled={previous === undefined}
          onClick={() => previous && onSelectCheckpoint(previous.checkpoint_id)}
          className={navButton}
        >
          ← Previous
        </button>
        <button
          type="button"
          disabled={next === undefined}
          onClick={() => next && onSelectCheckpoint(next.checkpoint_id)}
          className={navButton}
        >
          Next →
        </button>
      </footer>
    </section>
  )
}

const navButton =
  'rounded-md px-3 py-1.5 text-sm font-medium text-sky-800 hover:bg-sky-50 focus-visible:ring-2 focus-visible:ring-sky-500 focus-visible:outline-none disabled:text-slate-300 disabled:hover:bg-transparent'

function WeatherRow({ name, value, risk }: { name: string; value: string; risk: RiskLabel }) {
  return (
    <tr>
      <th scope="row" className="py-0.5 font-normal">
        {name}
      </th>
      <td>{value}</td>
      <td>
        <RiskText label={risk} />
      </td>
    </tr>
  )
}

function RiskText({ label }: { label: RiskLabel }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span aria-hidden className="size-2.5 rounded-full" style={{ backgroundColor: RISK_STYLES[label].color }} />
      {riskText(label)}
    </span>
  )
}

function RiskBadge({ label }: { label: RiskLabel }) {
  return (
    <p className="flex items-center gap-2 font-medium">
      <span
        aria-hidden
        className={`size-4 rounded-full ${label === 'No Travel' ? 'ring-2 ring-offset-2 ring-[#3b0764]' : ''}`}
        style={{ backgroundColor: RISK_STYLES[label].color }}
      />
      {label === 'Unknown' ? 'No forecast for this checkpoint' : `Overall risk: ${riskText(label)}`}
    </p>
  )
}
