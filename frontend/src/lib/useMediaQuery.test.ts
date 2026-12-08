import { act, renderHook } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { WIDE_SCREEN, useMediaQuery } from './useMediaQuery'

/** A matchMedia whose answer the test changes, telling the listeners like a browser. */
function fakeMatchMedia(initial: boolean) {
  let matches = initial
  const listeners = new Set<() => void>()
  vi.stubGlobal('matchMedia', (query: string) => ({
    get matches() {
      return query === WIDE_SCREEN && matches
    },
    addEventListener: (_: 'change', listener: () => void) => listeners.add(listener),
    removeEventListener: (_: 'change', listener: () => void) => listeners.delete(listener),
  }))
  return {
    listeners,
    change(next: boolean) {
      matches = next
      act(() => listeners.forEach((listener) => listener()))
    },
  }
}

afterEach(() => vi.unstubAllGlobals())

describe('useMediaQuery', () => {
  it('answers the fallback where there is no matchMedia', () => {
    expect(renderHook(() => useMediaQuery(WIDE_SCREEN, true)).result.current).toBe(true)
    expect(renderHook(() => useMediaQuery(WIDE_SCREEN, false)).result.current).toBe(false)
  })

  it('follows the screen as it changes, and stops listening when unmounted', () => {
    const media = fakeMatchMedia(false)
    const { result, unmount } = renderHook(() => useMediaQuery(WIDE_SCREEN, true))
    expect(result.current).toBe(false)

    media.change(true) // the phone is turned sideways
    expect(result.current).toBe(true)
    media.change(false)
    expect(result.current).toBe(false)

    unmount()
    expect(media.listeners.size).toBe(0)
  })

  it('copes with a matchMedia that cannot report changes', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false }))
    expect(renderHook(() => useMediaQuery(WIDE_SCREEN, true)).result.current).toBe(false)
  })
})
