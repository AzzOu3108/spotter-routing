/**
 * The departure is entered as a local date and time in the **origin's** time zone and
 * sent as ISO 8601 with that zone's offset (backend/README.md). These functions are
 * pure: the current time is always passed in.
 */
import { DateTime } from 'luxon'

/** The backend accepts a departure from 15 minutes ago up to 7 days ahead, both included. */
export const MAX_DEPARTURE_IN_PAST_MINUTES = 15
export const MAX_DEPARTURE_AHEAD_DAYS = 7

const DATE_FORMAT = 'yyyy-MM-dd'
const TIME_FORMAT = 'HH:mm'
const ISO_FORMAT = "yyyy-MM-dd'T'HH:mm:ssZZ"

/** The local departure as the date and time inputs hold it. */
export interface LocalDeparture {
  /** `yyyy-MM-dd`, as `<input type="date">` gives it. */
  date: string
  /** `HH:mm`, as `<input type="time">` gives it. */
  time: string
}

export type DepartureResult =
  | { ok: true; instant: DateTime; iso: string }
  | { ok: false; message: string }

/**
 * The instant a local date and time stand for in `zone`.
 *
 * A time that doesn't exist (skipped when clocks move forward) is rejected. A time that
 * happens twice (when clocks move back) uses the earlier of the two, daylight time.
 */
export function resolveDeparture(local: LocalDeparture, zone: string): DepartureResult {
  if (local.date === '' || local.time === '') {
    return { ok: false, message: 'Enter a departure date and time' }
  }
  const wallClock = DateTime.fromFormat(`${local.date} ${local.time}`, `${DATE_FORMAT} ${TIME_FORMAT}`, {
    zone,
  })
  if (!wallClock.isValid) return { ok: false, message: 'Enter a valid departure date and time' }

  // Luxon moves a skipped time forward (02:30 becomes 03:30), so a changed wall clock
  // means the entered time does not exist.
  if (wallClock.toFormat(`${DATE_FORMAT} ${TIME_FORMAT}`) !== `${local.date} ${local.time}`) {
    const day = DateTime.fromFormat(local.date, DATE_FORMAT).toFormat('LLL d, yyyy')
    return {
      ok: false,
      message: `This time doesn't exist on ${day} in ${zone} (clocks move forward). Choose another time.`,
    }
  }

  const earliest = wallClock
    .getPossibleOffsets()
    .reduce((first, candidate) => (candidate.toMillis() < first.toMillis() ? candidate : first))
  return { ok: true, instant: earliest, iso: earliest.toFormat(ISO_FORMAT) }
}

/** The backend's window check, with its messages; `null` when the departure is accepted. */
export function departureWindowError(instant: DateTime, now: DateTime): string | null {
  if (instant < now.minus({ minutes: MAX_DEPARTURE_IN_PAST_MINUTES })) {
    return 'Departure time must not be more than 15 minutes in the past'
  }
  if (instant > now.plus({ days: MAX_DEPARTURE_AHEAD_DAYS })) {
    return 'Departure time must not be more than 7 days ahead'
  }
  return null
}

/** The earliest and latest dates the date picker offers, in the origin's zone. */
export function departureDateRange(now: DateTime, zone: string): { min: string; max: string } {
  const local = now.setZone(zone)
  return {
    min: local.minus({ minutes: MAX_DEPARTURE_IN_PAST_MINUTES }).toFormat(DATE_FORMAT),
    max: local.plus({ days: MAX_DEPARTURE_AHEAD_DAYS }).toFormat(DATE_FORMAT),
  }
}

/** A sensible first value: the next quarter hour in the origin's zone. */
export function suggestedDeparture(now: DateTime, zone: string): LocalDeparture {
  const local = now.setZone(zone).startOf('minute')
  const next = local.plus({ minutes: 15 - (local.minute % 15) })
  return { date: next.toFormat(DATE_FORMAT), time: next.toFormat(TIME_FORMAT) }
}

/** "America/Chicago (CST)": the zone and its abbreviation at `at`. */
export function zoneLabel(zone: string, at: DateTime): string {
  // en-US gives US abbreviations (CST, MDT); other locales may give "GMT-6".
  const local = at.setZone(zone).setLocale('en-US')
  return `${zone} (${local.offsetNameShort ?? local.toFormat('ZZ')})`
}
