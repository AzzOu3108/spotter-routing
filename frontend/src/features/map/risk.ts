/**
 * How each risk level looks and reads. Colour is never the only signal: every level
 * has a text label, and No Travel also gets an extra dark ring on the map.
 */
import type { ExpressionSpecification } from 'maplibre-gl'
import type { RiskLabel } from '../../types/api'

export interface RiskStyle {
  /** Fill colour on the map and in the legend. */
  color: string
  /** What the UI says. Unknown is "No forecast", never a guessed level. */
  text: string
}

/** Lowest to highest, then Unknown: the legend order. */
export const RISK_LEVELS: readonly RiskLabel[] = ['Low', 'Moderate', 'High', 'Severe', 'No Travel', 'Unknown']

export const RISK_STYLES: Record<RiskLabel, RiskStyle> = {
  Low: { color: '#16a34a', text: 'Low' },
  Moderate: { color: '#eab308', text: 'Moderate' },
  High: { color: '#f97316', text: 'High' },
  Severe: { color: '#dc2626', text: 'Severe' },
  'No Travel': { color: '#3b0764', text: 'No Travel' },
  Unknown: { color: '#9ca3af', text: 'No forecast' },
}

export function riskText(label: RiskLabel): string {
  return RISK_STYLES[label].text
}

/** MapLibre colour for a feature's `risk` property. */
export const RISK_COLOR_EXPRESSION: ExpressionSpecification = [
  'match',
  ['get', 'risk'],
  'Low',
  RISK_STYLES.Low.color,
  'Moderate',
  RISK_STYLES.Moderate.color,
  'High',
  RISK_STYLES.High.color,
  'Severe',
  RISK_STYLES.Severe.color,
  'No Travel',
  RISK_STYLES['No Travel'].color,
  RISK_STYLES.Unknown.color, // Unknown, and anything unexpected
]

/**
 * Route identity colours, in the routes' order. They stay clear of the risk palette so
 * a line is never read as a risk level.
 */
export const ROUTE_COLORS = ['#2563eb', '#c026d3', '#0f766e'] as const

export function routeColor(index: number): string {
  return ROUTE_COLORS[index % ROUTE_COLORS.length] ?? ROUTE_COLORS[0]
}
