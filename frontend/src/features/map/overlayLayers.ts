/**
 * The trip overlay on the map: three GeoJSON sources and the layers drawn from them.
 *
 * Data is set once per analysis (`setOverlayData`). Selecting a route or a checkpoint
 * only changes paint properties and filters (`applySelection`), and moving the forecast
 * slider only changes the heatmap's weight (`applyForecastHour`), so the map never
 * re-parses the data and React never re-renders the map.
 *
 * Layer order, bottom to top: the base map's land and roads, the corridor heatmap, the
 * base map's place names, then the routes and checkpoints, so the heatmap never hides
 * what the user reads.
 */
import type { FeatureCollection } from 'geojson'
import type {
  ExpressionSpecification,
  FilterSpecification,
  GeoJSONSource,
  Map as MapLibreMap,
  StyleSpecification,
} from 'maplibre-gl'
import { HEAT_INTENSITY, HEAT_LEVELS, heatColor, heatWeight } from './corridorHeat'
import type { OverlayData } from './overlayData'
import { RISK_COLOR_EXPRESSION, RISK_STYLES } from './risk'

export const SOURCE = { corridor: 'trip-corridor', routes: 'trip-routes', checkpoints: 'trip-checkpoints' } as const

/** The corridor heatmap: one layer per risk level, Low (bottom) to No Travel (top). */
export const HEAT_LAYERS = HEAT_LEVELS.map(({ score }) => ({ id: `trip-corridor-heat-${score}`, score }))

export const LAYER = {
  /** Wide and invisible, so a thin line is easy to click. */
  routeHit: 'trip-route-hit',
  routeLine: 'trip-route-line',
  noTravelRing: 'trip-checkpoint-no-travel-ring',
  checkpoint: 'trip-checkpoint',
  selectedRing: 'trip-checkpoint-selected',
  label: 'trip-checkpoint-label',
} as const

/** Checkpoint numbers appear from this zoom on, so the country view stays readable. */
export const LABEL_MIN_ZOOM = 7

/** A plain background, used when the base map style cannot be loaded. */
export const BLANK_STYLE: StyleSpecification = {
  version: 8,
  sources: {},
  layers: [{ id: 'background', type: 'background', paint: { 'background-color': '#eef2f5' } }],
}

const EMPTY: FeatureCollection = { type: 'FeatureCollection', features: [] }
const NOTHING: FilterSpecification = ['==', ['get', 'route_id'], '']

/**
 * Add the sources and layers, empty, to a style that just loaded (a new style starts
 * without them). `labels` needs the style's glyphs, which the blank fallback style does
 * not have.
 */
export function addOverlay(map: MapLibreMap, { labels }: { labels: boolean }): void {
  map.addSource(SOURCE.corridor, { type: 'geojson', data: EMPTY })
  map.addSource(SOURCE.routes, { type: 'geojson', data: EMPTY })
  map.addSource(SOURCE.checkpoints, { type: 'geojson', data: EMPTY })

  const placeNames = firstPlaceNameLayer(map)
  for (const { id, score } of HEAT_LAYERS) {
    map.addLayer(
      {
        id,
        type: 'heatmap',
        source: SOURCE.corridor,
        paint: {
          'heatmap-weight': heatWeight(0, score),
          'heatmap-intensity': HEAT_INTENSITY,
          'heatmap-color': heatColor(score),
        },
      },
      placeNames,
    )
  }

  map.addLayer({
    id: LAYER.routeHit,
    type: 'line',
    source: SOURCE.routes,
    paint: { 'line-color': '#000000', 'line-opacity': 0, 'line-width': 16 },
  })
  map.addLayer({
    id: LAYER.routeLine,
    type: 'line',
    source: SOURCE.routes,
    layout: { 'line-join': 'round', 'line-cap': 'round' },
    paint: { 'line-color': ['get', 'color'], 'line-width': 3, 'line-opacity': 0.45 },
  })
  // No Travel never relies on colour alone: it gets a second, dark ring.
  map.addLayer({
    id: LAYER.noTravelRing,
    type: 'circle',
    source: SOURCE.checkpoints,
    filter: NOTHING,
    paint: {
      'circle-radius': 10,
      'circle-color': 'rgba(0, 0, 0, 0)',
      'circle-stroke-color': RISK_STYLES['No Travel'].color,
      'circle-stroke-width': 2.5,
    },
  })
  map.addLayer({
    id: LAYER.checkpoint,
    type: 'circle',
    source: SOURCE.checkpoints,
    filter: NOTHING,
    paint: {
      'circle-color': RISK_COLOR_EXPRESSION,
      'circle-radius': ['case', ['get', 'is_endpoint'], 7, 5],
      'circle-stroke-color': ['case', ['get', 'is_endpoint'], '#0f172a', '#ffffff'],
      'circle-stroke-width': ['case', ['get', 'is_endpoint'], 2.5, 1.5],
    },
  })
  map.addLayer({
    id: LAYER.selectedRing,
    type: 'circle',
    source: SOURCE.checkpoints,
    filter: NOTHING,
    paint: {
      'circle-radius': 12,
      'circle-color': 'rgba(0, 0, 0, 0)',
      'circle-stroke-color': '#0f172a',
      'circle-stroke-width': 3,
    },
  })
  if (labels) {
    map.addLayer({
      id: LAYER.label,
      type: 'symbol',
      source: SOURCE.checkpoints,
      minzoom: LABEL_MIN_ZOOM,
      filter: NOTHING,
      layout: {
        'text-field': ['get', 'label'],
        'text-font': ['Noto Sans Regular'],
        'text-size': 11,
        'text-anchor': 'top',
        'text-offset': [0, 0.9],
      },
      paint: { 'text-color': '#0f172a', 'text-halo-color': '#ffffff', 'text-halo-width': 1.5 },
    })
  }
}

/** Replace the corridor, routes and checkpoints: once per analysis. */
export function setOverlayData(map: MapLibreMap, data: OverlayData | null): void {
  source(map, SOURCE.corridor)?.setData(data?.corridor ?? EMPTY)
  source(map, SOURCE.routes)?.setData(data?.routes ?? EMPTY)
  source(map, SOURCE.checkpoints)?.setData(data?.checkpoints ?? EMPTY)
  if (data !== null) {
    for (const { id, score } of HEAT_LAYERS) {
      map.setPaintProperty(id, 'heatmap-radius', data.heat.radius)
      map.setPaintProperty(id, 'heatmap-opacity', data.heat.opacity(score))
    }
  }
}

/** Show the corridor forecast `hour` hours after departure: paint changes only, no data. */
export function applyForecastHour(map: MapLibreMap, hour: number): void {
  for (const { id, score } of HEAT_LAYERS) map.setPaintProperty(id, 'heatmap-weight', heatWeight(hour, score))
}

/**
 * Emphasise the selected route, show only its checkpoints, and ring the selected
 * checkpoint. Paint and filter changes only: no new data.
 */
export function applySelection(map: MapLibreMap, routeId: string | null, checkpointId: string | null): void {
  const selected: ExpressionSpecification = ['==', ['get', 'route_id'], routeId ?? '']
  map.setPaintProperty(LAYER.routeLine, 'line-width', ['case', selected, 6, 3])
  map.setPaintProperty(LAYER.routeLine, 'line-opacity', ['case', selected, 1, 0.45])
  // Draw the selected route above the others.
  map.setLayoutProperty(LAYER.routeLine, 'line-sort-key', ['case', selected, 1, 0])
  map.setFilter(LAYER.checkpoint, selected)
  map.setFilter(LAYER.noTravelRing, ['all', selected, ['==', ['get', 'risk'], 'No Travel']])
  if (map.getLayer(LAYER.label) !== undefined) map.setFilter(LAYER.label, selected)
  map.setFilter(LAYER.selectedRing, ['==', ['get', 'checkpoint_id'], checkpointId ?? ''])
}

/** The base map's first label layer: the heatmap goes under it, so place names stay readable. */
function firstPlaceNameLayer(map: MapLibreMap): string | undefined {
  return map.getStyle().layers.find((layer) => layer.type === 'symbol')?.id
}

function source(map: MapLibreMap, id: string): GeoJSONSource | undefined {
  return map.getSource<GeoJSONSource>(id)
}
