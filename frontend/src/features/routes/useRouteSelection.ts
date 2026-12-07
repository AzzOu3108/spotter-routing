import { useCallback, useState } from 'react'
import type { AnalyzeTripResponse, Checkpoint, Route } from '../../types/api'

export interface RouteSelection {
  route: Route | null
  checkpoint: Checkpoint | null
  selectRoute: (routeId: string) => void
  /** Select a checkpoint (its route too), or close the checkpoint with null. */
  selectCheckpoint: (checkpointId: string | null) => void
}

interface Selected {
  result: AnalyzeTripResponse | null
  routeId: string | null
  checkpointId: string | null
}

/** A new analysis starts on its recommended route, with no checkpoint open. */
function startOf(result: AnalyzeTripResponse | null): Selected {
  return { result, routeId: result?.recommendation.route_id ?? null, checkpointId: null }
}

/**
 * Which route and checkpoint are selected, shared by the map, the checkpoint panel
 * and the route cards. A selection made for an older analysis never carries over.
 */
export function useRouteSelection(result: AnalyzeTripResponse | null): RouteSelection {
  const [stored, setStored] = useState<Selected>(() => startOf(result))
  const current = stored.result === result ? stored : startOf(result)

  const route = result?.routes.find((candidate) => candidate.route_id === current.routeId) ?? null
  const checkpoint = route?.checkpoints.find((candidate) => candidate.checkpoint_id === current.checkpointId) ?? null

  const selectRoute = useCallback(
    (routeId: string) =>
      setStored((previous) => {
        const base = previous.result === result ? previous : startOf(result)
        if (!result?.routes.some((candidate) => candidate.route_id === routeId)) return base
        // Keep the open checkpoint only if it belongs to the route.
        return { result, routeId, checkpointId: base.routeId === routeId ? base.checkpointId : null }
      }),
    [result],
  )

  const selectCheckpoint = useCallback(
    (checkpointId: string | null) =>
      setStored((previous) => {
        const base = previous.result === result ? previous : startOf(result)
        if (checkpointId === null) return { ...base, checkpointId: null }
        const owner = result?.routes.find((candidate) =>
          candidate.checkpoints.some((cp) => cp.checkpoint_id === checkpointId),
        )
        return owner === undefined ? base : { result, routeId: owner.route_id, checkpointId }
      }),
    [result],
  )

  return { route, checkpoint, selectRoute, selectCheckpoint }
}
