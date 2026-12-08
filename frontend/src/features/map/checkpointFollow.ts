/**
 * Where the selected checkpoint can be seen on the map, and how far to move the map
 * when it cannot. Plain geometry in pixels, relative to the map's top-left corner, so
 * it is tested without a map.
 *
 * Panels are drawn over the map (the checkpoint panel, the legend, the forecast slider).
 * A checkpoint under one of them is as hidden as one off-screen.
 */

export interface Point {
  x: number
  y: number
}

export interface Size {
  width: number
  height: number
}

/** A rectangle by its edges. */
export interface Box {
  left: number
  top: number
  right: number
  bottom: number
}

/** Room kept around the checkpoint: its selection ring is 12 px with a 3 px stroke. */
export const RING_MARGIN_PX = 24

/**
 * The smallest uncovered area the map moves a checkpoint into. On a phone the open
 * checkpoint panel leaves less than this, and moving the map under it would show nothing.
 */
export const MIN_FREE_PX = 64

/** Whether a checkpoint at `point` can be seen: on the map and under no panel, ring included. */
export function isInView(point: Point, size: Size, covers: readonly Box[]): boolean {
  const onMap = contains(inset({ left: 0, top: 0, right: size.width, bottom: size.height }, RING_MARGIN_PX), point)
  return onMap && !covers.some((cover) => strictlyInside(inset(cover, -RING_MARGIN_PX), point))
}

/**
 * The largest part of the map no panel covers, as the box the checkpoint's centre may
 * take, or null when it is smaller than MIN_FREE_PX either way. Each panel is cut off
 * from the side that keeps the most map: a tall panel on the left takes a strip from
 * the left, a short one at the bottom a strip from the bottom.
 */
export function uncoveredArea(size: Size, covers: readonly Box[]): Box | null {
  let free = inset({ left: 0, top: 0, right: size.width, bottom: size.height }, RING_MARGIN_PX)
  for (const cover of covers) {
    const around = inset(cover, -RING_MARGIN_PX)
    // A panel clear of the area leaves one cut as it is, which is then the largest.
    const cuts: Box[] = [
      { ...free, left: Math.max(free.left, around.right) },
      { ...free, right: Math.min(free.right, around.left) },
      { ...free, top: Math.max(free.top, around.bottom) },
      { ...free, bottom: Math.min(free.bottom, around.top) },
    ]
    free = cuts.reduce((best, cut) => (area(cut) > area(best) ? cut : best))
  }
  const large = free.right - free.left >= MIN_FREE_PX && free.bottom - free.top >= MIN_FREE_PX
  return large ? free : null
}

/**
 * How far from the map's centre the checkpoint should end up, in pixels, to sit in the
 * middle of the uncovered area; null when it is already in view or there is nowhere
 * to put it.
 */
export function followOffset(point: Point, size: Size, covers: readonly Box[]): Point | null {
  if (isInView(point, size, covers)) return null
  const free = uncoveredArea(size, covers)
  if (free === null) return null
  return {
    x: (free.left + free.right) / 2 - size.width / 2,
    y: (free.top + free.bottom) / 2 - size.height / 2,
  }
}

/** A box shrunk by `by` on each side (grown when negative). */
function inset(box: Box, by: number): Box {
  return { left: box.left + by, top: box.top + by, right: box.right - by, bottom: box.bottom - by }
}

function contains(box: Box, { x, y }: Point): boolean {
  return x >= box.left && x <= box.right && y >= box.top && y <= box.bottom
}

/** Inside and not on the edge: a ring that just touches a panel is still whole. */
function strictlyInside(box: Box, { x, y }: Point): boolean {
  return x > box.left && x < box.right && y > box.top && y < box.bottom
}

function area(box: Box): number {
  return Math.max(0, box.right - box.left) * Math.max(0, box.bottom - box.top)
}
