import { describe, expect, it } from 'vitest'
import { OVERLAP_PX, stackOverlapping } from './truckMarkers'

describe('stackOverlapping', () => {
  it('has no stacks without trucks', () => {
    expect(stackOverlapping([])).toEqual([])
  })

  it('keeps trucks apart when their badges do not overlap', () => {
    expect(stackOverlapping([{ x: 0, y: 0 }, { x: OVERLAP_PX, y: 0 }, { x: 0, y: 100 }])).toEqual([[0], [1], [2]])
  })

  it('stacks overlapping trucks under the first one, in priority order', () => {
    expect(stackOverlapping([{ x: 10, y: 10 }, { x: 10, y: 10 }, { x: 30, y: 10 }])).toEqual([[0, 1, 2]])
  })

  it('measures overlap from the top truck, which never moves', () => {
    // 2 overlaps 1 but not 0, the top of the only stack: it starts a stack of its own.
    expect(stackOverlapping([{ x: 0, y: 0 }, { x: 20, y: 0 }, { x: 40, y: 0 }])).toEqual([[0, 1], [2]])
  })

  it('puts a truck on the first stack it overlaps', () => {
    expect(stackOverlapping([{ x: 0, y: 0 }, { x: 50, y: 0 }, { x: 25, y: 0 }])).toEqual([[0, 2], [1]])
  })

  it('measures the distance in both directions', () => {
    expect(stackOverlapping([{ x: 0, y: 0 }, { x: 20, y: 20 }])).toEqual([[0], [1]]) // 28.3 px apart
    expect(stackOverlapping([{ x: 0, y: 0 }, { x: 19, y: 19 }])).toEqual([[0, 1]]) // 26.9 px apart
  })
})
