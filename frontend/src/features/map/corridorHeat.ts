/**
 * The corridor heatmap: its GeoJSON (built once per analysis) and its paint.
 *
 * Every corridor point is one feature carrying its risk score (0 Low to 4 No Travel)
 * for each hour after departure as `h0` ... `h48`. An hour without a forecast has no
 * key, so the point weighs nothing at that hour: it is left out, never drawn as Low.
 * The slider then changes only `heatmap-weight` to read another key; the data never
 * changes (see overlayLayers.ts).
 *
 * IMPLEMENTATION DECISION (DEV-24): one heatmap layer per risk level, stacked from Low
 * to No Travel, not one heatmap whose density picks the colour. MapLibre adds up the
 * kernels of neighbouring points, so on a dense grid one density layer showed Moderate
 * points as High (measured on the Chicago-Denver corridor). Here the layer for a level
 * counts the points at that level or above (weight 1, else 0) and turns solid where
 * enough of them are near. The map is a set of smooth risk bands: no place shows a
 * level that no point near it has, and a band reaches at most about half a grid step
 * past its own points. Colours between samples are smoothed for display, not
 * measured: the legend says so.
 *
 * MapLibre's kernel is a Gaussian: a point adds weight x intensity x 0.399 x
 * e^(-4.5 (d / radius)^2) to the density at distance d.
 */
import type { Feature, FeatureCollection, Point } from 'geojson'
import type { ExpressionSpecification } from 'maplibre-gl'
import type { Corridor } from '../../types/api'
import { RISK_STYLES } from './risk'

export type CorridorFeatureProperties = Partial<Record<string, number>>

/** The property holding a point's risk score at `hour` hours after departure. */
export function hourKey(hour: number): string {
  return `h${hour}`
}

export function corridorFeatures(corridor: Corridor): FeatureCollection<Point, CorridorFeatureProperties> {
  return {
    type: 'FeatureCollection',
    features: corridor.points.map((coordinates, index): Feature<Point, CorridorFeatureProperties> => {
      const properties: CorridorFeatureProperties = {}
      corridor.risk_score[index]?.forEach((score, hour) => {
        if (score !== null) properties[hourKey(hour)] = score
      })
      return { type: 'Feature', geometry: { type: 'Point', coordinates }, properties }
    }),
  }
}

/**
 * The risk levels drawn, lowest first (the stacking order), with their scores and
 * opacity. Low is only a faint tint: it covers most of a corridor and needs no
 * attention, so it must not bury the base map and the routes. The other bands are
 * nearly opaque, so the faint Low under them barely changes their colour.
 */
export const HEAT_LEVELS = [
  { score: 0, label: 'Low', opacity: 0.35 },
  { score: 1, label: 'Moderate', opacity: 0.8 },
  { score: 2, label: 'High', opacity: 0.8 },
  { score: 3, label: 'Severe', opacity: 0.8 },
  { score: 4, label: 'No Travel', opacity: 0.8 },
] as const

/**
 * Weight in the layer for `score`: 1 for a point at that level or above at `hour`, 0
 * otherwise. A point without a forecast reads as -1, below every level.
 */
export function heatWeight(hour: number, score: number): ExpressionSpecification {
  return ['case', ['>=', ['coalesce', ['get', hourKey(hour)], -1], score], 1, 0]
}

/**
 * 1 / 0.399 (the kernel's peak): an isolated point has density 1 at its centre. A band
 * turns solid between density SOFT_EDGE_START and SOFT_EDGE_END: around an isolated
 * point that is about 0.4 to 0.5 radius out, and two neighbours of the same level make
 * about 1 between them, so a band is continuous across a run of points.
 */
export const HEAT_INTENSITY = 1 / 0.3989
const SOFT_EDGE_START = 0.3
const SOFT_EDGE_END = 0.6

/** Transparent below the edge, the level's own colour above it (never another level's). */
export function heatColor(score: number): ExpressionSpecification {
  const color = RISK_STYLES[heatLevel(score).label].color
  return [
    'interpolate',
    ['linear'],
    ['heatmap-density'],
    // Below the first stop the colour stays at it: transparent.
    SOFT_EDGE_START,
    transparent(color),
    SOFT_EDGE_END,
    color,
  ]
}

/** Corridor samples are 16 km apart along the road and 20 km to each side. */
const MIN_SPACING_DEG = 0.2
const RADIUS_PER_SPACING = 1.3
/** Larger kernels cost a lot of drawing; beyond this zoom the heatmap fades out. */
export const MAX_RADIUS_PX = 400
/** Share of a band's opacity left once zoomed in past the largest radius. */
const FADED_SHARE = 0.25
/** Web Mercator at zoom 0: 512 px for 360° of longitude. */
const PX_PER_DEGREE_AT_ZOOM_0 = 512 / 360

export interface HeatPaint {
  radius: ExpressionSpecification
  /** Each band's opacity, by its score. */
  opacity: (score: number) => ExpressionSpecification
}

/**
 * Radius tied to the grid: the spacing of the points in pixels, which doubles with
 * every zoom level, up to MAX_RADIUS_PX. A degree of latitude is longer on the map than
 * one of longitude (by 1 / cos(latitude)), so the spacing is measured north to south,
 * where the gaps are widest.
 */
export function heatPaint(corridor: Corridor): HeatPaint {
  const spacingDeg = Math.max(corridor.cell_size_deg ?? 0, MIN_SPACING_DEG)
  const radiusAtZoom0 =
    (RADIUS_PER_SPACING * spacingDeg * PX_PER_DEGREE_AT_ZOOM_0) / Math.cos(toRadians(meanLatitude(corridor)))
  const zoomAtMax = Math.log2(MAX_RADIUS_PX / radiusAtZoom0)
  return {
    radius: ['interpolate', ['exponential', 2], ['zoom'], 0, radiusAtZoom0, zoomAtMax, MAX_RADIUS_PX],
    // Past the largest radius the points drift apart; the checkpoints take over.
    opacity: (score) => {
      const { opacity } = heatLevel(score)
      return ['interpolate', ['linear'], ['zoom'], zoomAtMax, opacity, zoomAtMax + 1.5, opacity * FADED_SHARE]
    },
  }
}

function heatLevel(score: number): (typeof HEAT_LEVELS)[number] {
  const level = HEAT_LEVELS.find((candidate) => candidate.score === score)
  if (level === undefined) throw new RangeError(`No heatmap level for score ${score}`)
  return level
}

function meanLatitude(corridor: Corridor): number {
  if (corridor.points.length === 0) return 0
  return corridor.points.reduce((sum, [, lat]) => sum + lat, 0) / corridor.points.length
}

function toRadians(degrees: number): number {
  return (degrees * Math.PI) / 180
}

/** "#16a34a" as fully transparent "rgba(22, 163, 74, 0)", so edges do not fade through grey. */
function transparent(hex: string): string {
  const value = Number.parseInt(hex.slice(1), 16)
  return `rgba(${(value >> 16) & 255}, ${(value >> 8) & 255}, ${value & 255}, 0)`
}
