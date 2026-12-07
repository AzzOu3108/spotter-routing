import 'maplibre-gl/dist/maplibre-gl.css'
import { MapLibreMap, NavigationControl, setWorkerUrl } from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import { useEffect, useRef, useState } from 'react'
import { MAP_STYLE_URL, US_VIEW } from '../../lib/config'

// Vite bundles MapLibre's web worker as its own file; MapLibre must be told where.
setWorkerUrl(workerUrl)

type MapProblem = 'unsupported' | 'tiles'

const PROBLEM_TEXT: Record<MapProblem, string> = {
  unsupported:
    'The map cannot be shown in this browser (WebGL is not available). Trip results still work.',
  tiles: 'Some map tiles could not be loaded. The map may look incomplete; results are unaffected.',
}

/**
 * The base map. It fills its parent, so the parent must have a height (a map in a
 * container with no height renders blank).
 */
export function MapView() {
  const containerRef = useRef<HTMLDivElement>(null)
  const [problem, setProblem] = useState<MapProblem | null>(null)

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
        attributionControl: { compact: true },
      })
    } catch {
      // The browser refused to create the map (no WebGL): report it from here, where
      // the external failure happens.
      // oxlint-disable-next-line react/set-state-in-effect
      setProblem('unsupported')
      return
    }
    map.addControl(new NavigationControl({ showCompass: false }), 'top-right')
    // A listener stops MapLibre from throwing or logging the error itself; a failed
    // style or tile request must not break the page.
    map.on('error', () => setProblem('tiles'))
    return () => map.remove()
  }, [])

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
