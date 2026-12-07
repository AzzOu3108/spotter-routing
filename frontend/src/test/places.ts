import type { PlaceSuggestion } from '../types/api'

/** Geocode results as the backend returns them, for tests. */
export const CHICAGO: PlaceSuggestion = {
  id: 'chicago',
  label: 'Chicago, IL',
  state: 'IL',
  lat: 41.8781,
  lon: -87.6298,
  timezone: 'America/Chicago',
}

export const DENVER: PlaceSuggestion = {
  id: 'denver',
  label: 'Denver, CO',
  state: 'CO',
  lat: 39.7392,
  lon: -104.9903,
  timezone: 'America/Denver',
}

export const DENVER_SUBURB: PlaceSuggestion = {
  id: 'denver-suburb',
  label: 'Glendale, CO',
  state: 'CO',
  lat: 39.7392 + 0.0144, // 0.995 mi north of DENVER
  lon: -104.9903,
  timezone: 'America/Denver',
}

export const PHOENIX: PlaceSuggestion = {
  id: 'phoenix',
  label: 'Phoenix, AZ',
  state: 'AZ',
  lat: 33.4484,
  lon: -112.074,
  timezone: 'America/Phoenix',
}
