/**
 * One truck marker per route, where the truck is at the forecast slider's hour.
 *
 * The positions come from the backend (`positions_by_hour`, the same timeline as the
 * checkpoint ETAs), one per hour after departure, so nothing is interpolated here.
 * Markers are DOM elements: moving one is a `setLngLat`, never new map data.
 */
import { Marker } from 'maplibre-gl'
import type { Map as MapLibreMap } from 'maplibre-gl'
import type { Route } from '../../types/api'
import { routeColor } from './risk'

export interface TruckMarkers {
  /** Move every truck to its position `hour` hours after departure. */
  update(hour: number): void
  remove(): void
}

/** The badge is Tailwind's size-7. */
const BADGE_SIZE_PX = 28

interface Truck {
  route: Route
  marker: Marker
  tag: HTMLElement
  added: boolean
}

/** Trucks for `routes`, placed where they are `startHour` hours after departure. */
export function addTruckMarkers(map: MapLibreMap, routes: readonly Route[], startHour: number): TruckMarkers {
  const trucks: Truck[] = routes.map((route, index) => {
    const { element, tag } = truckElement(routeColor(index))
    // The badge's centre is the position: anchored at the top, lifted by half its height.
    const marker = new Marker({ element, anchor: 'top', offset: [0, -BADGE_SIZE_PX / 2] })
    return { route, marker, tag, added: false }
  })
  const update = (hour: number) => {
    for (const truck of trucks) {
      const position = truck.route.positions_by_hour[hour]
      if (position === undefined) continue // the schema always gives 49; keep the last one
      truck.tag.textContent = position.arrived ? `${truck.route.label} · arrived` : truck.route.label
      truck.marker.setLngLat(position.coordinates)
      // Added once, after it has a position (MapLibre cannot place a marker without one).
      if (!truck.added) {
        truck.marker.addTo(map)
        truck.added = true
      }
    }
  }
  update(startHour)
  return {
    update,
    remove: () => {
      for (const { marker } of trucks) marker.remove()
    },
  }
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
