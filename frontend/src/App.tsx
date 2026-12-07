import { MapView } from './features/map/MapView'
import { TripPanel } from './features/trip/TripPanel'

/**
 * Full-screen layout: the side panel on the left (on top on narrow screens) and the
 * map filling the rest. The map's parent always has an explicit height.
 */
export default function App() {
  return (
    <div className="flex h-dvh w-full flex-col md:flex-row">
      <div className="max-h-[45dvh] shrink-0 md:h-full md:max-h-none md:w-[380px]">
        <TripPanel />
      </div>
      <main className="relative min-h-0 flex-1" aria-label="Map">
        <MapView />
      </main>
    </div>
  )
}
