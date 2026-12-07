/**
 * Text for the checkpoint panel. Times are shown in the origin's time zone (the zone
 * the departure was entered in); a missing value always reads "No forecast".
 */
import { DateTime } from 'luxon'

export const NO_FORECAST = 'No forecast'

/** "Tue, Dec 8, 10:42 AM MST". */
export function formatEta(iso: string, zone: string): string {
  return inZone(iso, zone).toFormat('ccc, LLL d, h:mm a ZZZZ')
}

/** "11:00 AM MST": a forecast hour, given in UTC. */
export function formatHour(utcIso: string, zone: string): string {
  return inZone(utcIso, zone).toFormat('h:mm a ZZZZ')
}

export function formatMiles(miles: number): string {
  return `${miles.toLocaleString('en-US', { minimumFractionDigits: 1, maximumFractionDigits: 1 })} mi`
}

export function formatSpeed(mph: number | null): string {
  return mph === null ? NO_FORECAST : `${mph.toFixed(1)} mph`
}

/** Rain and snow are inches per hour, to the hundredth (the thresholds' precision). */
export function formatRate(inchesPerHour: number | null): string {
  return inchesPerHour === null ? NO_FORECAST : `${inchesPerHour.toFixed(2)} in/hr`
}

function inZone(iso: string, zone: string): DateTime {
  const time = DateTime.fromISO(iso, { setZone: true }).setZone(zone).setLocale('en-US')
  if (!time.isValid) throw new Error(`Invalid time ${iso} in ${zone}`)
  return time
}
