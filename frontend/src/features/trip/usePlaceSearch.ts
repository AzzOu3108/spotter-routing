import { useEffect, useState } from 'react'
import { MIN_PLACE_QUERY_LENGTH, searchPlaces } from '../../api/geocode'
import type { PlaceSuggestion } from '../../types/api'

/** Wait this long after the last keystroke before searching (the backend caches each query). */
export const SEARCH_DEBOUNCE_MS = 300

export type PlaceSearch =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'done'; results: PlaceSuggestion[] }
  | { status: 'error'; message: string }

type Answer = { status: 'done'; results: PlaceSuggestion[] } | { status: 'error'; message: string }

/**
 * Suggestions for `text`, searched after a pause in typing. A newer query cancels the
 * request still in flight, so an old answer never replaces a newer one.
 */
export function usePlaceSearch(text: string, enabled: boolean): PlaceSearch {
  const query = text.trim()
  const active = enabled && query.length >= MIN_PLACE_QUERY_LENGTH
  const [answer, setAnswer] = useState<{ query: string; result: Answer } | null>(null)

  useEffect(() => {
    if (!active) return
    const controller = new AbortController()
    const timer = setTimeout(() => {
      searchPlaces(query, controller.signal)
        .then((results) => setAnswer({ query, result: { status: 'done', results } }))
        .catch((error: unknown) => {
          if (controller.signal.aborted) return
          const message = error instanceof Error ? error.message : 'Place search failed.'
          setAnswer({ query, result: { status: 'error', message } })
        })
    }, SEARCH_DEBOUNCE_MS)
    return () => {
      clearTimeout(timer)
      controller.abort()
    }
  }, [query, active])

  if (!active) return { status: 'idle' }
  if (answer === null || answer.query !== query) return { status: 'loading' }
  return answer.result
}
