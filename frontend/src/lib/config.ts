/**
 * App-wide constants. Nothing here is secret: the map style needs no key.
 *
 * OpenFreeMap (checked 2026-12-07, https://openfreemap.org/ and /tos/): the public
 * instance is free with no key, registration or view limits, commercial use is
 * allowed, and there is no SLA. MapLibre shows the required OpenMapTiles and
 * OpenStreetMap attribution from the style automatically, so the attribution control
 * must stay enabled.
 */

/** A light base map, so weather colours stand out on top of it. */
export const MAP_STYLE_URL = 'https://tiles.openfreemap.org/styles/positron'

/** The contiguous US, used before any trip is shown. */
export const US_VIEW = { center: [-98.6, 39.8] as [number, number], zoom: 3.6 }
