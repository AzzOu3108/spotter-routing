import { Fragment, useId } from 'react'
import { formatDuration, formatMiles, formatPercent, formatRiskScore } from '../../lib/format'
import type { Route } from '../../types/api'
import { routeColor } from '../map/risk'

interface RouteCardsProps {
  /** In the response's order, which gives each route its colour on the map. */
  routes: readonly Route[]
  selectedRouteId: string | null
  onSelectRoute: (routeId: string) => void
}

/**
 * One card per route, best first (by the backend's rank). The numbers are the
 * backend's, at the precision it ranked them, so a card never contradicts the
 * recommendation. Selecting a card selects the route on the map.
 */
export function RouteCards({ routes, selectedRouteId, onSelectRoute }: RouteCardsProps) {
  const ranked = routes.map((route, index) => ({ route, color: routeColor(index) })).sort((a, b) => a.route.rank - b.route.rank)

  return (
    <ol aria-label="Route options" className="flex flex-col gap-2">
      {ranked.map(({ route, color }) => (
        <li key={route.route_id}>
          <RouteCard
            route={route}
            color={color}
            selected={route.route_id === selectedRouteId}
            onSelect={() => onSelectRoute(route.route_id)}
          />
        </li>
      ))}
    </ol>
  )
}

interface RouteCardProps {
  route: Route
  color: string
  selected: boolean
  onSelect: () => void
}

// The button is named by the route label alone and described by the rest, so a screen
// reader says "Route 2, toggle button" before the numbers. The {' '} between spans
// keep words apart in that description; in flex and grid boxes they take no space.
function RouteCard({ route, color, selected, onSelect }: RouteCardProps) {
  const { summary } = route
  const id = useId()
  return (
    <button
      type="button"
      aria-pressed={selected}
      aria-labelledby={`${id}-label`}
      aria-describedby={`${id}-details`}
      onClick={onSelect}
      className={`block w-full rounded-lg border bg-white p-3 text-left text-sm text-slate-800 transition-colors hover:bg-slate-50 focus-visible:ring-2 focus-visible:ring-sky-500 focus-visible:outline-none ${
        selected ? 'border-sky-600 ring-1 ring-sky-600' : 'border-slate-200'
      }`}
    >
      <span className="flex items-center gap-2">
        <span aria-hidden className="h-1.5 w-5 shrink-0 rounded-full" style={{ backgroundColor: color }} />
        <span id={`${id}-label`} className="font-semibold text-slate-900">
          {route.label}
        </span>{' '}
        <span className="ml-auto text-xs text-slate-500">
          {formatMiles(summary.total_miles)} · {formatDuration(route.duration_seconds)}
        </span>
      </span>

      <span id={`${id}-details`} className="block">
        <span className="sr-only">
          {formatMiles(summary.total_miles)}, {formatDuration(route.duration_seconds)}.
        </span>{' '}
        <TimeWithStops route={route} />{' '}
        <Badges route={route} />{' '}
        <span className="mt-2 grid grid-cols-3 gap-x-2 gap-y-1 text-xs">
          <Stat label="No Travel" value={formatMiles(summary.no_travel_miles)} alert={summary.no_travel_miles > 0} />{' '}
          <Stat label="Severe" value={formatMiles(summary.severe_miles)} alert={summary.severe_miles > 0} />{' '}
          <Stat label="High" value={formatMiles(summary.high_miles)} alert={summary.high_miles > 0} />{' '}
          <Stat label="Average risk" value={formatRiskScore(summary.average_risk_score)} />{' '}
          <Stat label="Forecast" value={formatPercent(summary.forecast_coverage_pct)} />
        </span>
      </span>
    </button>
  )
}

/** Inside a button only phrasing content is allowed, so a stat is a pair of spans. */
function Stat({ label, value, alert = false }: { label: string; value: string; alert?: boolean }) {
  return (
    <span className="flex flex-col">
      <span className="text-slate-500">{label}</span>{' '}
      <span className={alert ? 'font-semibold text-red-700' : 'text-slate-800'}>{value}</span>
    </span>
  )
}

/** The trip time with the rest stops, when the trip includes rest breaks (DEV-28). */
function TimeWithStops({ route }: { route: Route }) {
  const stops = route.rest_stops
  if (stops.length === 0) return null
  const stopped = stops.reduce((sum, stop) => sum + stop.duration_seconds, 0)
  const breaks = stops.filter((stop) => stop.kind === 'break').length
  const rests = stops.length - breaks
  const parts = [plural(breaks, 'break'), plural(rests, 'rest')].filter((part) => part !== '')
  return (
    <span className="mt-1 block text-xs text-slate-600">
      {formatDuration(route.duration_seconds + stopped)} with {parts.join(' and ')}.
    </span>
  )
}

function plural(count: number, noun: string): string {
  return count === 0 ? '' : `${count} ${noun}${count === 1 ? '' : 's'}`
}

function Badges({ route }: { route: Route }) {
  const badges: { text: string; className: string }[] = []
  if (route.recommended) badges.push({ text: 'Recommended', className: 'bg-emerald-100 text-emerald-900' })
  if (route.summary.has_no_travel) badges.push({ text: 'Unsafe: No Travel segments', className: 'bg-purple-100 text-purple-950' })
  if (route.summary.incomplete) badges.push({ text: 'Incomplete forecast', className: 'bg-amber-100 text-amber-900' })
  if (route.source === 'via_point_alternative') badges.push({ text: 'Via-point alternative', className: 'bg-slate-100 text-slate-700' })
  if (route.source === 'dev_fixture') badges.push({ text: 'DEV FIXTURE', className: 'bg-orange-100 text-orange-900' })
  if (badges.length === 0) return null

  return (
    <span className="mt-2 flex flex-wrap gap-1">
      {badges.map((badge) => (
        <Fragment key={badge.text}>
          <span className={`rounded px-1.5 py-0.5 text-xs font-medium ${badge.className}`}>{badge.text}</span>{' '}
        </Fragment>
      ))}
    </span>
  )
}
