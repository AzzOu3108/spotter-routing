/**
 * One truck marker per route, where the truck is at the forecast slider's hour.
 *
 * The positions come from the backend (`positions_by_hour`, the same timeline as the
 * checkpoint ETAs), one per hour after departure, so nothing is interpolated here.
 * Markers are DOM elements: moving one is a `setLngLat`, never new map data.
 *
 * Trucks often share a spot: all of them at departure, the arrived ones at the
 * destination. Overlapping trucks are stacked with the selected route's truck on top
 * (by default the recommended one, ranked first). Its tag says how many trucks the
 * stack holds, and the ones below peek out to the upper right so their colours show.
 */
import { Marker } from 'maplibre-gl'
import type { Map as MapLibreMap } from 'maplibre-gl'
import type { Route } from '../../types/api'
import { routeColor } from './risk'

export interface TruckMarkers {
  /** Move every truck to its position `hour` hours after departure. */
  update(hour: number): void
  /** Put this route's truck on top wherever trucks overlap. */
  select(routeId: string | null): void
  remove(): void
}

/** The badge is Tailwind's size-7. */
const BADGE_SIZE_PX = 28

/** Badges whose centres are closer than this overlap: they are drawn as one stack. */
export const OVERLAP_PX = BADGE_SIZE_PX

/** How far each truck below the top one peeks out, up and to the right. */
export const FAN_PX = 6

/** What a truck looks like on the page. */
interface Look {
  text: string
  tagHidden: boolean
  zIndex: string
  offset: [number, number]
}

interface Truck {
  route: Route
  marker: Marker
  tag: HTMLElement
  /** Where it is, once it has had a position. */
  at: [number, number] | null
  arrived: boolean
  /** What is on the page, so a frame only writes what changed. */
  look: Look | null
}

/** Trucks for `routes`, placed where they are `startHour` hours after departure. */
export function addTruckMarkers(
  map: MapLibreMap,
  routes: readonly Route[],
  startHour: number,
  selectedRouteId: string | null,
): TruckMarkers {
  const trucks: Truck[] = routes.map((route, index) => {
    const { element, tag } = truckElement(routeColor(index))
    // The badge's centre is the position: anchored at the top, lifted by half its height.
    const marker = new Marker({ element, anchor: 'top', offset: [0, -BADGE_SIZE_PX / 2] })
    return { route, marker, tag, at: null, arrived: false, look: null }
  })
  let selected = selectedRouteId

  /** Re-stack the placed trucks: after they move, the selection changes or the zoom changes. */
  const arrange = () => {
    const order = priorityOrder(
      trucks.filter((truck) => truck.at !== null),
      selected,
    )
    for (const stack of stackOverlapping(order.map((truck) => map.project(truck.at!)))) {
      stack.forEach((index, depth) => {
        const truck = order[index]!
        const label = truck.arrived ? `${truck.route.label} · arrived` : truck.route.label
        show(truck, {
          text: stack.length > 1 ? `${label} · +${stack.length - 1} more` : label,
          tagHidden: depth > 0,
          // The first in priority is drawn above every other truck, overlapping or not.
          zIndex: String(order.length - index),
          offset: [depth * FAN_PX, -BADGE_SIZE_PX / 2 - depth * FAN_PX],
        })
      })
    }
  }

  const update = (hour: number) => {
    for (const truck of trucks) {
      const position = truck.route.positions_by_hour[hour]
      if (position === undefined) continue // the schema always gives 49; keep the last one
      truck.marker.setLngLat(position.coordinates)
      // Added once, after it has a position (MapLibre cannot place a marker without one).
      if (truck.at === null) truck.marker.addTo(map)
      truck.at = position.coordinates
      truck.arrived = position.arrived
    }
    arrange()
  }

  update(startHour)
  // Zooming moves trucks closer together or further apart on screen; panning does not.
  map.on('zoom', arrange)
  return {
    update,
    select: (routeId) => {
      selected = routeId
      arrange()
    },
    remove: () => {
      map.off('zoom', arrange)
      for (const { marker } of trucks) marker.remove()
    },
  }
}

/** The selected route's truck first, then the rest by rank (the recommended route is first). */
function priorityOrder(trucks: readonly Truck[], selectedRouteId: string | null): Truck[] {
  const isSelected = (truck: Truck) => Number(truck.route.route_id === selectedRouteId)
  return [...trucks].sort((a, b) => isSelected(b) - isSelected(a) || a.route.rank - b.route.rank)
}

/**
 * Stacks of overlapping trucks, from their screen points in priority order. Each stack
 * lists indexes into `points`, its top (highest-priority) truck first. A truck joins
 * the first stack whose top truck it overlaps, so a top truck never moves.
 */
export function stackOverlapping(points: readonly { x: number; y: number }[]): number[][] {
  const stacks: number[][] = []
  points.forEach((point, index) => {
    const stack = stacks.find(([top]) => {
      const topPoint = points[top!]!
      return Math.hypot(topPoint.x - point.x, topPoint.y - point.y) < OVERLAP_PX
    })
    if (stack === undefined) stacks.push([index])
    else stack.push(index)
  })
  return stacks
}

/** Write what changed to the truck's element. */
function show(truck: Truck, next: Look) {
  const previous = truck.look
  if (next.text !== previous?.text) truck.tag.textContent = next.text
  if (next.tagHidden !== previous?.tagHidden) truck.tag.hidden = next.tagHidden
  if (next.zIndex !== previous?.zIndex) truck.marker.getElement().style.zIndex = next.zIndex
  if (next.offset[0] !== previous?.offset[0] || next.offset[1] !== previous.offset[1]) truck.marker.setOffset(next.offset)
  truck.look = next
}

/**
 * A route-coloured truck with the route's name under it. Hidden from screen readers:
 * the forecast panel says where each truck is in words.
 */
function truckElement(color: string): { element: HTMLElement; tag: HTMLElement } {
  const element = document.createElement('div')
  element.className = 'pointer-events-none flex flex-col items-center'
  element.setAttribute('aria-hidden', 'true')
  element.dataset.testid = 'truck-marker'

  const badge = document.createElement('div')
  badge.className = 'flex size-7 items-center justify-center rounded-full border-2 border-white shadow-md'
  badge.style.backgroundColor = color
  badge.innerHTML = TRUCK_ICON

  const tag = document.createElement('span')
  tag.className =
    'mt-0.5 rounded bg-white/90 px-1 text-[10px] leading-4 font-semibold whitespace-nowrap text-slate-900 shadow-sm'

  element.append(badge, tag)
  return { element, tag }
}

/** A fixed, local SVG (not user input), so `innerHTML` is safe here. */
const TRUCK_ICON =
  '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="white" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' +
  '<path d="M1 4h13v11H1z"/><path d="M14 8h4l4 4v3h-8z"/><circle cx="5.5" cy="17.5" r="2"/><circle cx="17.5" cy="17.5" r="2"/></svg>'
