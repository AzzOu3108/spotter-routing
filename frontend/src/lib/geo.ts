// The backend's constants (trips/domain/geo.py): the IUGG mean radius in miles.
const EARTH_MEAN_RADIUS_KM = 6371.0088
const KM_PER_MILE = 1.609344
const EARTH_RADIUS_MILES = EARTH_MEAN_RADIUS_KM / KM_PER_MILE

export interface LatLon {
  lat: number
  lon: number
}

/** Great-circle distance in miles (the backend's `haversine_miles`). */
export function haversineMiles(a: LatLon, b: LatLon): number {
  const toRadians = (degrees: number) => (degrees * Math.PI) / 180
  const dLat = toRadians(b.lat - a.lat)
  const dLon = toRadians(b.lon - a.lon)
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRadians(a.lat)) * Math.cos(toRadians(b.lat)) * Math.sin(dLon / 2) ** 2
  return 2 * EARTH_RADIUS_MILES * Math.asin(Math.min(1, Math.sqrt(h)))
}
