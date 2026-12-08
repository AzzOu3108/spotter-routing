import { useRef } from 'react'
import { CheckpointInspector } from './features/checkpoint/CheckpointInspector'
import { ForecastPanel, NoForecastNotice } from './features/forecast/ForecastPanel'
import { useForecastHour } from './features/forecast/forecastHour'
import { MapLegend } from './features/map/MapLegend'
import { MapView } from './features/map/MapView'
import { RouteResults } from './features/routes/RouteResults'
import { useRouteSelection } from './features/routes/useRouteSelection'
import { TripPanel } from './features/trip/TripPanel'
import { useAnalysis } from './features/trip/useAnalysis'
import { WIDE_SCREEN, useMediaQuery } from './lib/useMediaQuery'

/**
 * Full-screen layout: the side panel on the left (on top on narrow screens) and the
 * map filling the rest. The map's parent always has an explicit height. The analysis
 * and the route selection live here because the panel and the map both use them.
 */
export default function App() {
  const analysis = useAnalysis()
  const result = analysis.state.status === 'success' ? analysis.state.result : null
  const selection = useRouteSelection(result)
  // The slider and the map share the hour outside React state, so moving the slider
  // never re-renders this component or the map.
  const forecastHour = useForecastHour(result)
  // The panels over the map: the map keeps a selected checkpoint out from under them.
  const inspectorPanel = useRef<HTMLElement>(null)
  const legend = useRef<HTMLElement>(null)
  const forecastPanel = useRef<HTMLElement>(null)
  // On a phone the open checkpoint panel is a sheet over the bottom of the map, where
  // the legend and the slider are: they step aside (state kept) so the keyboard never
  // reaches controls hidden under it.
  const wide = useMediaQuery(WIDE_SCREEN, true)
  const bottomPanelsAside = !wide && selection.checkpoint !== null

  return (
    <div className="flex h-dvh w-full flex-col md:flex-row">
      <div className="max-h-[45dvh] shrink-0 md:h-full md:max-h-none md:w-95">
        <TripPanel analysis={analysis}>
          <RouteResults
            status={analysis.state.status}
            result={result}
            selectedRouteId={selection.route?.route_id ?? null}
            onSelectRoute={selection.selectRoute}
          />
        </TripPanel>
      </div>
      <main className="relative min-h-0 flex-1" aria-label="Map">
        {/* Before the map, so the keyboard reaches it right after the form, not after the map's controls. */}
        {result !== null && (
          <CheckpointInspector
            route={selection.route}
            checkpoint={selection.checkpoint}
            zone={result.trip.origin_timezone}
            onSelectCheckpoint={selection.selectCheckpoint}
            panelRef={inspectorPanel}
          />
        )}
        {result !== null && (
          <>
            {/* The legend and the slider share the bottom of the map: side by side on wide
                screens, stacked on phones, so they never overlap. Below them is room for
                the map's credits, which wrap to two lines on a phone. */}
            <div
              hidden={bottomPanelsAside}
              className="pointer-events-none absolute inset-x-3 bottom-14 z-10 flex flex-col gap-2 md:bottom-8 md:flex-row md:items-end md:justify-between"
            >
              <MapLegend ref={legend} result={result} />
              <ForecastPanel ref={forecastPanel} result={result} forecastHour={forecastHour} />
            </div>
            <NoForecastNotice result={result} forecastHour={forecastHour} />
          </>
        )}
        <MapView
          result={result}
          selectedRouteId={selection.route?.route_id ?? null}
          selectedCheckpointId={selection.checkpoint?.checkpoint_id ?? null}
          forecastHour={forecastHour}
          onSelectRoute={selection.selectRoute}
          onSelectCheckpoint={selection.selectCheckpoint}
          covers={[inspectorPanel, legend, forecastPanel]}
        />
      </main>
    </div>
  )
}
