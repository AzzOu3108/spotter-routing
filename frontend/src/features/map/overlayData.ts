/**
 * The analysis as GeoJSON for the map. Built once per analysis; selection never
 * rebuilds it (see overlayLayers.ts).
 */
import type { FeatureCollection, LineString, Point } from 'geojson'
import type { AnalyzeTripResponse, RiskLabel } from '../../types/api'
import { type CorridorFeatureProperties, type HeatPaint, corridorFeatures, heatPaint } from './corridorHeat'
import { routeColor } from './risk'

export interface RouteFeatureProperties {
  route_id: string
  label: string
  color: string
}

export interface CheckpointFeatureProperties {
  route_id: string
  checkpoint_id: string
  risk: RiskLabel
  is_endpoint: boolean
  /** Its 1-based position on the route, shown when zoomed in and in the panel. */
  label: string
}

export interface OverlayData {
  routes: FeatureCollection<LineString, RouteFeatureProperties>
  checkpoints: FeatureCollection<Point, CheckpointFeatureProperties>
  /** Weather risk around the routes, per hour after departure (the heatmap). */
  corridor: FeatureCollection<Point, CorridorFeatureProperties>
  /** The heatmap's radius and opacity, from the corridor's grid. */
  heat: HeatPaint
  /** [[west, south], [east, north]] around every route. */
  bounds: [[number, number], [number, number]]
}

export function overlayData(result: AnalyzeTripResponse): OverlayData {
  return {
    routes: {
      type: 'FeatureCollection',
      features: result.routes.map((route, index) => ({
        type: 'Feature',
        id: index,
        geometry: { type: 'LineString', coordinates: route.geometry.coordinates },
        properties: { route_id: route.route_id, label: route.label, color: routeColor(index) },
      })),
    },
    checkpoints: {
      type: 'FeatureCollection',
      features: result.routes.flatMap((route) =>
        route.checkpoints.map((checkpoint, index) => ({
          type: 'Feature' as const,
          geometry: { type: 'Point' as const, coordinates: [checkpoint.longitude, checkpoint.latitude] },
          properties: {
            route_id: route.route_id,
            checkpoint_id: checkpoint.checkpoint_id,
            risk: checkpoint.risk.overall,
            is_endpoint: checkpoint.is_endpoint,
            label: String(index + 1),
          },
        })),
      ),
    },
    corridor: corridorFeatures(result.corridor),
    heat: heatPaint(result.corridor),
    bounds: routesBounds(result),
  }
}

function routesBounds(result: AnalyzeTripResponse): [[number, number], [number, number]] {
  let west = Infinity
  let south = Infinity
  let east = -Infinity
  let north = -Infinity
  for (const route of result.routes) {
    for (const [lon, lat] of route.geometry.coordinates) {
      west = Math.min(west, lon)
      east = Math.max(east, lon)
      south = Math.min(south, lat)
      north = Math.max(north, lat)
    }
  }
  return [
    [west, south],
    [east, north],
  ]
}
