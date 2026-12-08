import { describe, expect, it } from 'vitest'
import { type Box, MIN_FREE_PX, RING_MARGIN_PX, followOffset, isInView, uncoveredArea } from './checkpointFollow'

// A desktop map, 1000 x 800 px.
const MAP = { width: 1000, height: 800 }
// The open checkpoint panel: top-left, 320 px wide, most of the height.
const PANEL: Box = { left: 12, top: 12, right: 332, bottom: 612 }
// The legend and the forecast slider along the bottom.
const LEGEND: Box = { left: 12, top: 640, right: 212, bottom: 768 }
const SLIDER: Box = { left: 652, top: 520, right: 988, bottom: 768 }

describe('isInView', () => {
  it('sees a checkpoint on the map and under no panel', () => {
    expect(isInView({ x: 600, y: 300 }, MAP, [PANEL])).toBe(true)
  })

  it('does not see one under a panel, or so close to it that the ring is cut', () => {
    expect(isInView({ x: 100, y: 300 }, MAP, [PANEL])).toBe(false)
    expect(isInView({ x: PANEL.right + RING_MARGIN_PX - 1, y: 300 }, MAP, [PANEL])).toBe(false)
    expect(isInView({ x: PANEL.right + RING_MARGIN_PX, y: 300 }, MAP, [PANEL])).toBe(true)
  })

  it('does not see one off the map, or so close to the edge that the ring is cut', () => {
    expect(isInView({ x: -50, y: 300 }, MAP, [])).toBe(false)
    expect(isInView({ x: 600, y: 900 }, MAP, [])).toBe(false)
    expect(isInView({ x: MAP.width - RING_MARGIN_PX + 1, y: 300 }, MAP, [])).toBe(false)
    expect(isInView({ x: MAP.width - RING_MARGIN_PX, y: 300 }, MAP, [])).toBe(true)
    expect(isInView({ x: 600, y: RING_MARGIN_PX - 1 }, MAP, [])).toBe(false)
  })

  it('sees one in the gap between the legend and the slider', () => {
    expect(isInView({ x: 430, y: 720 }, MAP, [PANEL, LEGEND, SLIDER])).toBe(true)
  })
})

describe('uncoveredArea', () => {
  it('is the whole map, less the ring margin, with no panels', () => {
    expect(uncoveredArea(MAP, [])).toEqual({ left: 24, top: 24, right: 976, bottom: 776 })
  })

  it('takes a tall panel on the left off the left side', () => {
    expect(uncoveredArea(MAP, [PANEL])).toEqual({ left: 356, top: 24, right: 976, bottom: 776 })
  })

  it('takes a tall panel on the right off the right side', () => {
    const right: Box = { left: 668, top: 12, right: 988, bottom: 788 }

    expect(uncoveredArea(MAP, [right])).toEqual({ left: 24, top: 24, right: 644, bottom: 776 })
  })

  it('takes a short panel at the top off the top', () => {
    const button: Box = { left: 12, top: 12, right: 170, bottom: 50 }

    expect(uncoveredArea(MAP, [button])).toEqual({ left: 24, top: 74, right: 976, bottom: 776 })
  })

  it('takes the slider off the bottom beside the panel, and ignores a legend under the panel', () => {
    expect(uncoveredArea(MAP, [PANEL, LEGEND, SLIDER])).toEqual({ left: 356, top: 24, right: 976, bottom: 496 })
  })

  it('is null when the panels leave too little room, as on a phone', () => {
    const phone = { width: 390, height: 460 }
    const phonePanel: Box = { left: 12, top: 12, right: 378, bottom: 448 }

    expect(uncoveredArea(phone, [phonePanel])).toBeNull()
  })

  it('keeps a strip just large enough, and drops one just too small', () => {
    const map = { width: 400, height: 1000 }
    const top = (height: number): Box => ({ left: 0, top: 0, right: 400, bottom: height })
    // The strip left for the ring's centre: 1000 - margin - (bottom + margin).
    const leaving = (strip: number) => top(1000 - 2 * RING_MARGIN_PX - strip)

    expect(uncoveredArea(map, [leaving(MIN_FREE_PX)])).not.toBeNull()
    expect(uncoveredArea(map, [leaving(MIN_FREE_PX - 1)])).toBeNull()
  })
})

describe('followOffset', () => {
  it('leaves a checkpoint in view where it is', () => {
    expect(followOffset({ x: 600, y: 300 }, MAP, [PANEL, LEGEND, SLIDER])).toBeNull()
  })

  it('puts a checkpoint under the panel in the middle of the area beside it', () => {
    // Area 356..976 x 24..776: centre (666, 400), which is 166 px right of the map's centre.
    expect(followOffset({ x: 100, y: 300 }, MAP, [PANEL])).toEqual({ x: 166, y: 0 })
  })

  it('puts a checkpoint under the slider above it', () => {
    // Area 356..976 x 24..496: centre (666, 260).
    expect(followOffset({ x: 800, y: 600 }, MAP, [PANEL, LEGEND, SLIDER])).toEqual({ x: 166, y: -140 })
  })

  it('centres an off-screen checkpoint when nothing covers the map', () => {
    expect(followOffset({ x: -400, y: 1200 }, MAP, [])).toEqual({ x: 0, y: 0 })
  })

  it('leaves the map alone when there is no room to show the checkpoint', () => {
    const phonePanel: Box = { left: 12, top: 12, right: 378, bottom: 448 }

    expect(followOffset({ x: 100, y: 100 }, { width: 390, height: 460 }, [phonePanel])).toBeNull()
  })
})
