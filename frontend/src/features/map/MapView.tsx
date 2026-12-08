import 'maplibre-gl/dist/maplibre-gl.css'
import { MapLibreMap, NavigationControl, Popup, setWorkerUrl } from 'maplibre-gl'
import type { MapMouseEvent } from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import { type RefObject, useEffect, useMemo, useRef, useState } from 'react'
import { MAP_STYLE_URL, OPEN_METEO_ATTRIBUTION, US_VIEW } from '../../lib/config'
import { prefersReducedMotion } from '../../lib/motion'
import type { AnalyzeTripResponse, Checkpoint, RiskLabel } from '../../types/api'
import type { ForecastHour } from '../forecast/forecastHour'
import { type Box, followOffset } from './checkpointFollow'
import { overlayData } from './overlayData'
import { BLANK_STYLE, LAYER, addOverlay, applyForecastHour, applySelection, setOverlayData } from './overlayLayers'
import { riskText } from './risk'
import { type TruckMarkers, addTruckMarkers } from './truckMarkers'

// Vite bundles MapLibre's web worker as its own file; MapLibre must be told where.
setWorkerUrl(workerUrl)

type MapProblem = 'unsupported' | 'style' | 'tiles'

const PROBLEM_TEXT: Record<MapProblem, string> = {
  unsupported:
    'The map cannot be shown in this browser (WebGL is not available). Trip results still work.',
  style: 'The base map could not be loaded. Routes and checkpoints are shown on a plain background.',
  tiles: 'Some map tiles could not be loaded. The map may look incomplete; results are unaffected.',
}

/** Room around the routes when the map fits them. */
const FIT_PADDING = 56

export interface MapViewProps {
  result: AnalyzeTripResponse | null
  selectedRouteId: string | null
  selectedCheckpointId: string | null
  /** The forecast slider's hour. The map follows it without re-rendering. */
  forecastHour: ForecastHour
  onSelectRoute: (routeId: string) => void
  onSelectCheckpoint: (checkpointId: string) => void
  /**
   * Panels drawn over the map. A selected checkpoint under one of them counts as
   * hidden, and the map moves it beside them.
   */
  covers?: readonly RefObject<HTMLElement | null>[]
}

/**
 * The map with the trip overlay. One MapLibre map is created on mount and kept: new
 * results replace the overlay data once, and selection only restyles it. The forecast
 * slider's hour is followed through a subscription, not a prop change, so moving the
 * slider restyles the corridor and moves the trucks without re-rendering this
 * component. A newly selected checkpoint that is off-screen or under a panel is
 * brought into view. The map fills its parent, so the parent must have a height.
 */
export function MapView({
  result,
  selectedRouteId,
  selectedCheckpointId,
  forecastHour,
  onSelectRoute,
  onSelectCheckpoint,
  covers = NO_COVERS,
}: MapViewProps) {
  const containerRef = useRef<HTMLDivElement>(null)
  const mapRef = useRef<MapLibreMap | null>(null)
  const [problem, setProblem] = useState<MapProblem | null>(null)
  // Bumped each time a style finishes loading and the overlay layers exist on it.
  const [styleVersion, setStyleVersion] = useState(0)
  const data = useMemo(() => (result === null ? null : overlayData(result)), [result])

  // Map events are registered once; they call the latest callbacks through this ref.
  const handlers = useRef({ onSelectRoute, onSelectCheckpoint })
  // Read when a checkpoint is selected, so a new list does not move the map by itself.
  const latestCovers = useRef(covers)
  // Read when new trucks are made, so they start with the selected route's on top.
  const latestRoute = useRef(selectedRouteId)
  useEffect(() => {
    handlers.current = { onSelectRoute, onSelectCheckpoint }
    latestCovers.current = covers
    latestRoute.current = selectedRouteId
  })

  useEffect(() => {
    const container = containerRef.current
    if (container === null) return

    let map: MapLibreMap
    try {
      map = new MapLibreMap({
        container,
        style: MAP_STYLE_URL,
        center: US_VIEW.center,
        zoom: US_VIEW.zoom,
        // No `compact` setting: MapLibre keeps the credits in full on a map wider than
        // 640 px. On a narrower one they start open and an ⓘ button folds them away
        // and back.
        attributionControl: { customAttribution: OPEN_METEO_ATTRIBUTION },
      })
    } catch {
      // The browser refused to create the map (no WebGL): report it from here, where
      // the external failure happens.
      // oxlint-disable-next-line react/set-state-in-effect
      setProblem('unsupported')
      return
    }
    mapRef.current = map
    map.addControl(new NavigationControl({ showCompass: false }), 'top-right')

    let styleLoaded = false
    let usingFallback = false
    map.on('style.load', () => {
      styleLoaded = true
      addOverlay(map, { labels: !usingFallback })
      setStyleVersion((version) => version + 1)
    })
    // A listener also stops MapLibre from throwing the error. A failed style leaves the
    // overlay with nothing to draw on, so it moves to a plain background; a failed
    // tile only leaves a gap.
    map.on('error', () => {
      if (!styleLoaded && !usingFallback) {
        usingFallback = true
        setProblem('style')
        // The failed style never loaded, so there is nothing to diff against.
        map.setStyle(BLANK_STYLE, { diff: false })
      } else if (!usingFallback) {
        setProblem('tiles')
      }
    })

    const popup = new Popup({ closeButton: false, closeOnClick: false, offset: 12 })
    const interactiveLayers = [LAYER.checkpoint, LAYER.routeHit]
    const featuresAt = (event: MapMouseEvent) =>
      map.getLayer(LAYER.checkpoint) === undefined
        ? []
        : map.queryRenderedFeatures(event.point, { layers: interactiveLayers })

    map.on('click', (event) => {
      const [feature] = featuresAt(event)
      if (feature === undefined) return
      const properties = feature.properties as Record<string, unknown>
      if (feature.layer.id === LAYER.checkpoint) handlers.current.onSelectCheckpoint(String(properties.checkpoint_id))
      else handlers.current.onSelectRoute(String(properties.route_id))
    })
    // The hover text names the risk in words; colour is never the only signal.
    map.on('mousemove', (event) => {
      const [feature] = featuresAt(event)
      map.getCanvas().style.cursor = feature === undefined ? '' : 'pointer'
      if (feature === undefined) {
        popup.remove()
        return
      }
      const properties = feature.properties as Record<string, unknown>
      const text =
        feature.layer.id === LAYER.checkpoint
          ? `Checkpoint ${String(properties.label)}: ${riskLine(properties.risk as RiskLabel)}`
          : String(properties.label)
      popup.setLngLat(event.lngLat).setText(text).addTo(map)
    })
    map.getCanvas().addEventListener('mouseleave', () => popup.remove())

    return () => {
      popup.remove()
      mapRef.current = null
      map.remove()
    }
  }, [])

  // New analysis: replace the overlay data and fit the routes, once per result.
  const pushed = useRef<{ styleVersion: number; data: typeof data }>({ styleVersion: 0, data: null })
  const fitted = useRef<typeof data>(null)
  useEffect(() => {
    const map = mapRef.current
    if (map === null || styleVersion === 0) return
    // A newly loaded style starts with empty sources.
    const onMap = pushed.current.styleVersion === styleVersion ? pushed.current.data : null
    if (onMap !== data) setOverlayData(map, data)
    pushed.current = { styleVersion, data }
    if (data !== null && fitted.current !== data) {
      fitted.current = data
      map.fitBounds(data.bounds, { padding: FIT_PADDING, maxZoom: 10 })
    }
  }, [data, styleVersion])

  // Selection: restyle only.
  useEffect(() => {
    const map = mapRef.current
    if (map === null || styleVersion === 0) return
    applySelection(map, selectedRouteId, selectedCheckpointId)
  }, [selectedRouteId, selectedCheckpointId, styleVersion])

  // A newly selected checkpoint off-screen or under a panel: move the map, keeping the
  // zoom, so it sits in the middle of the uncovered part. One already in view stays put.
  // Runs after the panels have rendered, so a panel the selection opened counts.
  useEffect(() => {
    const map = mapRef.current
    const container = containerRef.current
    const checkpoint = findCheckpoint(result, selectedCheckpointId)
    if (map === null || container === null || checkpoint === null) return
    // A map without a size yet has no uncovered area, so nothing moves.
    const frame = container.getBoundingClientRect()
    const center: [number, number] = [checkpoint.longitude, checkpoint.latitude]
    const offset = followOffset(
      map.project(center),
      { width: frame.width, height: frame.height },
      coverBoxes(frame, latestCovers.current),
    )
    if (offset === null) return
    map.easeTo({ center, offset: [offset.x, offset.y], animate: !prefersReducedMotion() })
  }, [result, selectedCheckpointId])

  // Forecast hour: the heatmap's weight follows the slider, at most once per frame. A
  // newly loaded style starts at hour 0, so the current hour is applied to it first.
  useEffect(() => {
    const map = mapRef.current
    if (map === null || styleVersion === 0) return
    applyForecastHour(map, forecastHour.get())
    return eachFrame(forecastHour, (hour) => applyForecastHour(map, hour))
  }, [forecastHour, styleVersion])

  // Truck markers: DOM elements over the map, so they do not depend on the style.
  const trucksRef = useRef<TruckMarkers | null>(null)
  useEffect(() => {
    const map = mapRef.current
    if (map === null || result === null) return
    const trucks = addTruckMarkers(map, result.routes, forecastHour.get(), latestRoute.current)
    trucksRef.current = trucks
    const stop = eachFrame(forecastHour, trucks.update)
    return () => {
      stop()
      trucks.remove()
      trucksRef.current = null
    }
  }, [result, forecastHour])

  // The selected route's truck goes on top wherever trucks overlap.
  useEffect(() => {
    trucksRef.current?.select(selectedRouteId)
  }, [selectedRouteId])

  return (
    <div className="relative h-full w-full">
      {/* Sized with h-full, not absolute positioning: MapLibre's CSS makes its
          container position: relative, which would collapse an inset-0 box to 0 px. */}
      <div ref={containerRef} className="h-full w-full" data-testid="map" />
      {problem !== null && (
        <p
          role="alert"
          className="absolute top-3 left-1/2 z-10 max-w-md -translate-x-1/2 rounded-md bg-amber-50 px-4 py-2 text-sm text-amber-900 shadow ring-1 ring-amber-200"
        >
          {PROBLEM_TEXT[problem]}
        </p>
      )}
    </div>
  )
}

const NO_COVERS: readonly RefObject<HTMLElement | null>[] = []

function findCheckpoint(result: AnalyzeTripResponse | null, checkpointId: string | null): Checkpoint | null {
  if (result === null || checkpointId === null) return null
  for (const route of result.routes) {
    const checkpoint = route.checkpoints.find((candidate) => candidate.checkpoint_id === checkpointId)
    if (checkpoint !== undefined) return checkpoint
  }
  return null
}

/** The panels' boxes relative to the map; a panel not shown has no size and covers nothing. */
function coverBoxes(frame: DOMRect, covers: readonly RefObject<HTMLElement | null>[]): Box[] {
  return covers.flatMap(({ current }) => {
    const rect = current?.getBoundingClientRect()
    if (rect === undefined || rect.width === 0 || rect.height === 0) return []
    return [
      { left: rect.left - frame.left, top: rect.top - frame.top, right: rect.right - frame.left, bottom: rect.bottom - frame.top },
    ]
  })
}

/**
 * Call `apply` with the newest hour on the next animation frame after it changes, so
 * a fast drag costs one restyle per frame however many input events it fires.
 */
function eachFrame(forecastHour: ForecastHour, apply: (hour: number) => void): () => void {
  let frame: number | null = null
  const unsubscribe = forecastHour.subscribe(() => {
    frame ??= requestAnimationFrame(() => {
      frame = null
      apply(forecastHour.get())
    })
  })
  return () => {
    unsubscribe()
    if (frame !== null) cancelAnimationFrame(frame)
  }
}

function riskLine(risk: RiskLabel): string {
  return risk === 'Unknown' ? riskText(risk) : `${riskText(risk)} risk`
}
