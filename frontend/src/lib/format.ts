/**
 * Text for trip results: route cards and the checkpoint panel. Times are shown in the
 * origin's time zone (the zone the departure was entered in); a missing value always
 * reads "No forecast". Miles and scores arrive rounded to 0.1 by the backend, the
 * precision the ranking compares, so they are shown at that precision, never rounded
 * again.
 */
import { DateTime } from 'luxon'

export const NO_FORECAST = 'No forecast'

/** "Tue, Dec 8, 10:42 AM MST". */
export function formatEta(iso: string, zone: string): string {
  return inZone(iso, zone).toFormat('ccc, LLL d, h:mm a ZZZZ')
}

/**
 * "+6 h · Tue, Dec 8, 2:00 PM MST": a time given as whole hours after departure. Real
 * hours are added, so a daylight-saving change shifts the clock time, not the gap.
 */
export function formatHoursAfter(departureIso: string, hours: number, zone: string): string {
  return `+${hours} h · ${inZone(departureIso, zone).plus({ hours }).toFormat('ccc, LLL d, h:mm a ZZZZ')}`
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

/**
 * "17 h 5 min": travel time, with the backend's wording and rounding (minutes rounded
 * half up) from the recommendation reason. The reason's "X faster" is the difference
 * rounded once, so it can be a minute off the difference of two rounded cards.
 */
export function formatDuration(seconds: number): string {
  const totalMinutes = Math.round(seconds / 60)
  if (totalMinutes === 0) return 'under a minute'
  const hours = Math.floor(totalMinutes / 60)
  const minutes = totalMinutes % 60
  if (hours === 0) return `${minutes} min`
  return minutes === 0 ? `${hours} h` : `${hours} h ${minutes} min`
}

/** Average risk on the 0 (Low) to 4 (No Travel) scale. */
export function formatRiskScore(score: number | null): string {
  return score === null ? NO_FORECAST : `${score.toFixed(1)} / 4`
}

/** "97.5%", "100%": forecast coverage, at the backend's 0.1 precision. */
export function formatPercent(percent: number): string {
  return `${percent.toLocaleString('en-US', { maximumFractionDigits: 1 })}%`
}

function inZone(iso: string, zone: string): DateTime {
  const time = DateTime.fromISO(iso, { setZone: true }).setZone(zone).setLocale('en-US')
  if (!time.isValid) throw new Error(`Invalid time ${iso} in ${zone}`)
  return time
}
