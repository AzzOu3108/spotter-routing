import { useCallback, useSyncExternalStore } from 'react'

/**
 * Tailwind's `md` breakpoint. From here up the side panel sits beside the map and the
 * panels over the map are shown in full; below it the screen is treated as a phone.
 */
export const WIDE_SCREEN = '(min-width: 768px)'

/**
 * Whether a media query matches, kept current as the window changes: a phone turned
 * sideways, a window resized. Where there is no matchMedia (jsdom, very old browsers),
 * the answer is `fallback`.
 */
export function useMediaQuery(query: string, fallback: boolean): boolean {
  const subscribe = useCallback(
    (onChange: () => void) => {
      const list = window.matchMedia?.(query)
      list?.addEventListener?.('change', onChange)
      return () => list?.removeEventListener?.('change', onChange)
    },
    [query],
  )
  return useSyncExternalStore(subscribe, () => window.matchMedia?.(query).matches ?? fallback)
}
