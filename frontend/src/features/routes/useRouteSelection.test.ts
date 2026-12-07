import { act, renderHook } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ANALYSIS, withRoutes } from '../../test/analysis'
import type { AnalyzeTripResponse } from '../../types/api'
import { useRouteSelection } from './useRouteSelection'

function selection(result: AnalyzeTripResponse | null = ANALYSIS) {
  return renderHook(({ current }) => useRouteSelection(current), { initialProps: { current: result } })
}

describe('useRouteSelection', () => {
  it('starts on the recommended route with no checkpoint open', () => {
    const recommendedSecond = { ...ANALYSIS, recommendation: { ...ANALYSIS.recommendation, route_id: 'route_2' } }
    const { result } = selection(recommendedSecond)

    expect(result.current.route?.route_id).toBe('route_2')
    expect(result.current.checkpoint).toBeNull()
  })

  it('selects nothing without an analysis', () => {
    const { result } = selection(null)

    act(() => result.current.selectRoute('route_1'))
    act(() => result.current.selectCheckpoint('route_1_cp_001'))

    expect(result.current.route).toBeNull()
    expect(result.current.checkpoint).toBeNull()
  })

  it('opens a checkpoint and selects its route', () => {
    const { result } = selection()

    act(() => result.current.selectCheckpoint('route_2_cp_001'))

    expect(result.current.route?.route_id).toBe('route_2')
    expect(result.current.checkpoint?.checkpoint_id).toBe('route_2_cp_001')
  })

  it('keeps the open checkpoint when its route is selected again, and closes it for another route', () => {
    const { result } = selection()
    act(() => result.current.selectCheckpoint('route_1_cp_002'))

    act(() => result.current.selectRoute('route_1'))
    expect(result.current.checkpoint?.checkpoint_id).toBe('route_1_cp_002')

    act(() => result.current.selectRoute('route_3'))
    expect(result.current.route?.route_id).toBe('route_3')
    expect(result.current.checkpoint).toBeNull()

    act(() => result.current.selectRoute('route_1')) // back: the checkpoint stays closed
    expect(result.current.checkpoint).toBeNull()
  })

  it('closes the checkpoint and keeps the route', () => {
    const { result } = selection()
    act(() => result.current.selectCheckpoint('route_2_cp_001'))

    act(() => result.current.selectCheckpoint(null))

    expect(result.current.route?.route_id).toBe('route_2')
    expect(result.current.checkpoint).toBeNull()
  })

  it('ignores a route or checkpoint the analysis does not have', () => {
    const { result } = selection()
    act(() => result.current.selectCheckpoint('route_1_cp_001'))

    act(() => result.current.selectRoute('route_9'))
    act(() => result.current.selectCheckpoint('route_9_cp_000'))

    expect(result.current.route?.route_id).toBe('route_1')
    expect(result.current.checkpoint?.checkpoint_id).toBe('route_1_cp_001')
  })

  it('starts again on the recommended route for a new analysis', () => {
    const { result, rerender } = selection()
    act(() => result.current.selectCheckpoint('route_2_cp_001'))

    rerender({ current: withRoutes(2) })

    expect(result.current.route?.route_id).toBe('route_1')
    expect(result.current.checkpoint).toBeNull()
  })

  it('never reopens a checkpoint from the previous analysis', () => {
    const { result, rerender } = selection()
    act(() => result.current.selectCheckpoint('route_1_cp_001'))
    rerender({ current: withRoutes(2) }) // has route_1 and route_1_cp_001 too

    act(() => result.current.selectRoute('route_1'))

    expect(result.current.route?.route_id).toBe('route_1')
    expect(result.current.checkpoint).toBeNull()
  })

  it('applies a selection made right after a new analysis arrives', () => {
    const { result, rerender } = selection()
    act(() => result.current.selectRoute('route_3'))
    rerender({ current: withRoutes(2) })

    act(() => result.current.selectCheckpoint('route_2_cp_001'))

    expect(result.current.route?.route_id).toBe('route_2')
    expect(result.current.checkpoint?.checkpoint_id).toBe('route_2_cp_001')
  })
})
