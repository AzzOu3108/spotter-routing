import { DateTime } from 'luxon'
import { type Ref, useId, useMemo, useState, useSyncExternalStore } from 'react'
import { formatHour, formatHoursAfter, formatMiles } from '../../lib/format'
import { WIDE_SCREEN, useMediaQuery } from '../../lib/useMediaQuery'
import type { AnalyzeTripResponse, Route } from '../../types/api'
import { HEAT_LEVELS } from '../map/corridorHeat'
import { RISK_STYLES, routeColor } from '../map/risk'
import { pointsWithoutForecast } from './corridorCoverage'
import { FORECAST_HOURS, type ForecastHour } from './forecastHour'

interface ForecastProps {
  result: AnalyzeTripResponse
  forecastHour: ForecastHour
}

interface ForecastPanelProps extends ForecastProps {
  ref?: Ref<HTMLElement>
}

/**
 * The 0-48 h forecast slider, with what the heatmap shows at that hour and where each
 * truck is. Only this panel re-renders while the slider moves; the map follows the
 * hour on its own (see forecastHour.ts). The parent places it over the map.
 */
export function ForecastPanel({ result, forecastHour, ref }: ForecastPanelProps) {
  const { hour, total, missingNow, noForecastNow } = useForecastAt(result, forecastHour)
  const { corridor, trip } = result
  const routes = useMemo(() => routesWithColours(result.routes), [result.routes])
  const wide = useMediaQuery(WIDE_SCREEN, true)
  // Wide screens show the details at once; phones keep the map in view. Only the start
  // follows the screen: after that the details stay as the user left them.
  const [showDetails, setShowDetails] = useState(wide)
  const sliderId = useId()
  const notesId = useId()
  const weatherId = useId()
  const detailsId = useId()

  const time = formatHoursAfter(trip.departure_time, hour, trip.origin_timezone)
  const forecastHourIso = corridor.hours[hour]
  // The heatmap shows whole forecast hours; say which one when the departure is not on the hour.
  const weatherHour =
    forecastHourIso !== undefined && !sameInstant(forecastHourIso, trip.departure_time, hour)
      ? formatHour(forecastHourIso, trip.origin_timezone)
      : null

  return (
    <section
      ref={ref}
      aria-labelledby={`${sliderId}-heading`}
      className="pointer-events-auto flex w-full flex-col gap-1.5 rounded-lg bg-white/95 px-3 py-2.5 text-xs text-slate-700 shadow ring-1 ring-slate-200 md:w-84"
    >
      <div className="flex items-baseline justify-between gap-2">
        <h2 id={`${sliderId}-heading`} className="text-sm font-semibold text-slate-900">
          Weather along the corridor
        </h2>
        <button
          type="button"
          aria-expanded={showDetails}
          aria-controls={detailsId}
          onClick={() => setShowDetails((shown) => !shown)}
          className="shrink-0 rounded text-sky-800 underline-offset-2 hover:underline focus-visible:ring-2 focus-visible:ring-sky-500 focus-visible:outline-none"
        >
          {showDetails ? 'Hide details' : 'Show details'}
        </button>
      </div>
      <div className="flex flex-wrap items-baseline justify-between gap-x-2">
        <label htmlFor={sliderId} className="font-medium text-slate-900">
          Hours after departure
        </label>
        {/* The slider's value, which screen readers get from aria-valuetext. */}
        <output htmlFor={sliderId} aria-hidden className="font-medium text-slate-900 tabular-nums">
          {time}
        </output>
      </div>
      <input
        id={sliderId}
        type="range"
        min={0}
        max={FORECAST_HOURS}
        step={1}
        value={hour}
        aria-valuetext={time}
        aria-describedby={`${weatherId} ${notesId}`}
        onChange={(event) => forecastHour.set(Number(event.target.value))}
        className="w-full accent-sky-700"
      />
      <div aria-hidden className="flex justify-between text-[10px] text-slate-500">
        <span>Departure</span>
        <span>+24 h</span>
        <span>+48 h</span>
      </div>

      {weatherHour !== null && total > 0 && <p id={weatherId}>Weather shown for the hour from {weatherHour}.</p>}
      {/* Live, so a change in the data is heard; the hour itself is the slider's value. */}
      <div id={notesId} aria-live="polite" className="flex flex-col gap-1">
        {total === 0 ? (
          <p className="rounded bg-amber-50 px-2 py-1 text-amber-900 ring-1 ring-amber-200">
            {corridor.cell_size_deg === null
              ? 'No weather heatmap for this trip: it was left out to stay within the weather request limit.'
              : 'No weather heatmap for this trip.'}
          </p>
        ) : noForecastNow ? (
          <p className="rounded bg-amber-50 px-2 py-1 font-medium text-amber-900 ring-1 ring-amber-200">
            No forecast available at this hour.
          </p>
        ) : (
          missingNow > 0 && (
            <p>
              {missingNow} of {total} corridor points {missingNow === 1 ? 'has' : 'have'} no forecast at this hour.
            </p>
          )
        )}
      </div>

      {wide && <RankingNote />}

      <div id={detailsId} hidden={!showDetails} className="flex flex-col gap-1.5 border-t border-slate-200 pt-1.5">
        {/* On a phone the note waits with the details, so the panel leaves the map in view. */}
        {!wide && <RankingNote />}
        <ul aria-label="Trucks at this hour" className="flex flex-col gap-0.5">
          {routes.map(({ route, color }) => (
            <li key={route.route_id} className="flex items-center gap-1.5">
              <span aria-hidden className="size-2.5 rounded-full" style={{ backgroundColor: color }} />
              {route.label}: {truckText(route, hour)}
            </li>
          ))}
        </ul>

        {total > 0 && (
          <>
            <ul aria-label="Heatmap colours" className="flex flex-wrap gap-x-3 gap-y-0.5">
              {HEAT_LEVELS.map(({ label, opacity }) => (
                <li key={label} className="flex items-center gap-1">
                  {/* As faint or strong as the band on the map. */}
                  <span
                    aria-hidden
                    className="h-2.5 w-4 rounded-sm"
                    style={{ backgroundColor: RISK_STYLES[label].color, opacity }}
                  />
                  {RISK_STYLES[label].text}
                </li>
              ))}
            </ul>
            <p className="text-slate-600">
              {corridor.legend}. Each band shows the highest level among the nearby sample points; its edges are
              smoothed for display, not measured. Places with no forecast are left blank.
            </p>
          </>
        )}
      </div>
    </section>
  )
}

function RankingNote() {
  return (
    <p className="text-slate-600">
      Route ranking and checkpoint risks use each checkpoint's ETA forecast and don't change with this slider.
    </p>
  )
}

/**
 * Over the map when no corridor point has a forecast at the hour, so a blank corridor
 * reads as "no data", never as "no risk". The panel says it too, for screen readers.
 * In the middle on wide screens; a quarter of the way down on a phone, clear of the
 * panels at the bottom and of the checkpoint sheet.
 */
export function NoForecastNotice({ result, forecastHour }: ForecastProps) {
  const { hour, noForecastNow } = useForecastAt(result, forecastHour)
  if (!noForecastNow) return null
  return (
    <p
      aria-hidden
      className="pointer-events-none absolute top-1/4 left-1/2 z-10 -translate-x-1/2 -translate-y-1/2 rounded-md bg-amber-50/95 px-4 py-2 text-sm font-medium text-amber-900 shadow ring-1 ring-amber-200 md:top-1/2"
    >
      No forecast available at +{hour} h
    </p>
  )
}

/** The slider's hour and how much of the corridor has a forecast then. */
function useForecastAt(result: AnalyzeTripResponse, forecastHour: ForecastHour) {
  const hour = useSyncExternalStore(forecastHour.subscribe, forecastHour.get)
  const missing = useMemo(() => pointsWithoutForecast(result.corridor), [result.corridor])
  const total = result.corridor.points.length
  const missingNow = missing[hour] ?? total
  return { hour, total, missingNow, noForecastNow: total > 0 && missingNow === total }
}

/** Routes in ranked order, each with its map colour (from its place in the response). */
function routesWithColours(routes: readonly Route[]): { route: Route; color: string }[] {
  return routes.map((route, index) => ({ route, color: routeColor(index) })).sort((a, b) => a.route.rank - b.route.rank)
}

function truckText(route: Route, hour: number): string {
  const position = route.positions_by_hour[hour]
  if (position === undefined) return 'position unknown'
  if (position.arrived) return 'arrived'
  if (position.distance_from_start_miles === 0) return 'at the start'
  return `${formatMiles(position.distance_from_start_miles)} from the start`
}

function sameInstant(utcIso: string, departureIso: string, hours: number): boolean {
  return DateTime.fromISO(utcIso).toMillis() === DateTime.fromISO(departureIso).plus({ hours }).toMillis()
}
