import { CheckpointInspector } from './features/checkpoint/CheckpointInspector'
import { MapLegend } from './features/map/MapLegend'
import { MapView } from './features/map/MapView'
import { RouteResults } from './features/routes/RouteResults'
import { useRouteSelection } from './features/routes/useRouteSelection'
import { TripPanel } from './features/trip/TripPanel'
import { useAnalysis } from './features/trip/useAnalysis'

/**
 * Full-screen layout: the side panel on the left (on top on narrow screens) and the
 * map filling the rest. The map's parent always has an explicit height. The analysis
 * and the route selection live here because the panel and the map both use them.
 */
export default function App() {
  const analysis = useAnalysis()
  const result = analysis.state.status === 'success' ? analysis.state.result : null
  const selection = useRouteSelection(result)

  return (
    <div className="flex h-dvh w-full flex-col md:flex-row">
      <div className="max-h-[45dvh] shrink-0 md:h-full md:max-h-none md:w-[380px]">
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
          />
        )}
        <MapView
          result={result}
          selectedRouteId={selection.route?.route_id ?? null}
          selectedCheckpointId={selection.checkpoint?.checkpoint_id ?? null}
          onSelectRoute={selection.selectRoute}
          onSelectCheckpoint={selection.selectCheckpoint}
        />
        {result !== null && <MapLegend result={result} />}
      </main>
    </div>
  )
}
