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

/**
 * Open-Meteo's forecasts are licensed CC BY 4.0 (checked 2026-12-08,
 * https://open-meteo.com/en/licence): a link must sit next to anywhere their data is
 * shown. The weather is drawn on the map, so the credit goes in the map's attribution
 * control, which keeps it when the base map fails and the plain style replaces it.
 */
export const OPEN_METEO_URL = 'https://open-meteo.com/'
export const OPEN_METEO_ATTRIBUTION = `<a href="${OPEN_METEO_URL}" target="_blank" rel="noopener">Weather data by Open-Meteo.com</a>`

/** The contiguous US, used before any trip is shown. */
export const US_VIEW = { center: [-98.6, 39.8] as [number, number], zoom: 3.6 }
