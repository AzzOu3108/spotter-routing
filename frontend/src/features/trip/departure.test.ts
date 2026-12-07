import { DateTime, Settings } from 'luxon'
import { describe, expect, it } from 'vitest'
import {
  departureDateRange,
  departureWindowError,
  resolveDeparture,
  suggestedDeparture,
  zoneLabel,
} from './departure'

const CHICAGO = 'America/Chicago'
const DENVER = 'America/Denver'

function iso(date: string, time: string, zone: string): string {
  const result = resolveDeparture({ date, time }, zone)
  if (!result.ok) throw new Error(result.message)
  return result.iso
}

describe('resolveDeparture', () => {
  it('sends a Denver 08:00 departure on 8 Dec with the Mountain Standard offset', () => {
    expect(iso('2026-12-08', '08:00', DENVER)).toBe('2026-12-08T08:00:00-07:00')
  })

  it.each([
    ['2026-12-08', '08:00', CHICAGO, '2026-12-08T08:00:00-06:00'],
    ['2027-07-01', '08:00', CHICAGO, '2027-07-01T08:00:00-05:00'],
    ['2027-07-01', '08:00', DENVER, '2027-07-01T08:00:00-06:00'],
    ['2026-12-31', '23:45', DENVER, '2026-12-31T23:45:00-07:00'],
  ])('reads %s %s in %s as %s', (date, time, zone, expected) => {
    expect(iso(date, time, zone)).toBe(expected)
  })

  describe('spring forward (14 Mar 2027, 02:00 becomes 03:00)', () => {
    it.each([CHICAGO, DENVER])('rejects a time that does not exist in %s', (zone) => {
      const result = resolveDeparture({ date: '2027-03-14', time: '02:30' }, zone)

      expect(result).toEqual({
        ok: false,
        message: `This time doesn't exist on Mar 14, 2027 in ${zone} (clocks move forward). Choose another time.`,
      })
    })

    it('rejects the first skipped minute and accepts the minutes around the gap', () => {
      expect(resolveDeparture({ date: '2027-03-14', time: '02:00' }, CHICAGO).ok).toBe(false)
      expect(resolveDeparture({ date: '2027-03-14', time: '02:59' }, CHICAGO).ok).toBe(false)
      expect(iso('2027-03-14', '01:59', CHICAGO)).toBe('2027-03-14T01:59:00-06:00')
      expect(iso('2027-03-14', '03:00', CHICAGO)).toBe('2027-03-14T03:00:00-05:00')
    })
  })

  describe('fall back (7 Nov 2027, 01:00 to 01:59 happen twice)', () => {
    it.each([
      [CHICAGO, '2027-11-07T01:30:00-05:00'],
      [DENVER, '2027-11-07T01:30:00-06:00'],
    ])('uses the earlier, daylight-time offset in %s', (zone, expected) => {
      expect(iso('2027-11-07', '01:30', zone)).toBe(expected)
    })

    it('uses the only offset outside the repeated hour', () => {
      expect(iso('2027-11-07', '00:59', CHICAGO)).toBe('2027-11-07T00:59:00-05:00')
      expect(iso('2027-11-07', '02:00', CHICAGO)).toBe('2027-11-07T02:00:00-06:00')
    })
  })

  it('asks for a date and time when either is missing', () => {
    expect(resolveDeparture({ date: '', time: '08:00' }, CHICAGO)).toEqual({
      ok: false,
      message: 'Enter a departure date and time',
    })
    expect(resolveDeparture({ date: '2026-12-08', time: '' }, CHICAGO).ok).toBe(false)
  })

  it('rejects a date that does not exist', () => {
    expect(resolveDeparture({ date: '2027-02-30', time: '08:00' }, CHICAGO)).toEqual({
      ok: false,
      message: 'Enter a valid departure date and time',
    })
  })
})

describe('departureWindowError', () => {
  const now = DateTime.fromISO('2026-12-07T19:00:00Z')

  it('accepts from exactly 15 minutes ago to exactly 7 days ahead', () => {
    expect(departureWindowError(now.minus({ minutes: 15 }), now)).toBeNull()
    expect(departureWindowError(now, now)).toBeNull()
    expect(departureWindowError(now.plus({ days: 7 }), now)).toBeNull()
  })

  it('rejects older and later departures with the backend messages', () => {
    expect(departureWindowError(now.minus({ minutes: 15, milliseconds: 1 }), now)).toBe(
      'Departure time must not be more than 15 minutes in the past',
    )
    expect(departureWindowError(now.plus({ days: 7, milliseconds: 1 }), now)).toBe(
      'Departure time must not be more than 7 days ahead',
    )
  })
})

describe('departureDateRange', () => {
  it('uses the origin zone, including the 15 minutes before now', () => {
    // 00:05 on 7 Dec in Chicago: 15 minutes earlier is still 6 Dec.
    const now = DateTime.fromISO('2026-12-07T06:05:00Z')

    expect(departureDateRange(now, CHICAGO)).toEqual({ min: '2026-12-06', max: '2026-12-14' })
    expect(departureDateRange(now, DENVER)).toEqual({ min: '2026-12-06', max: '2026-12-13' })
  })
})

describe('suggestedDeparture', () => {
  it.each([
    ['2026-12-07T19:07:30Z', CHICAGO, { date: '2026-12-07', time: '13:15' }],
    ['2026-12-07T19:15:00Z', CHICAGO, { date: '2026-12-07', time: '13:30' }],
    ['2026-12-07T19:07:30Z', DENVER, { date: '2026-12-07', time: '12:15' }],
    ['2026-12-08T05:50:00Z', CHICAGO, { date: '2026-12-08', time: '00:00' }],
  ])('at %s in %s suggests the next quarter hour', (now, zone, expected) => {
    expect(suggestedDeparture(DateTime.fromISO(now), zone)).toEqual(expected)
  })
})

describe('zoneLabel', () => {
  it('names the zone and its abbreviation at that time', () => {
    expect(zoneLabel(CHICAGO, DateTime.fromISO('2026-12-08T14:00:00Z'))).toBe('America/Chicago (CST)')
    expect(zoneLabel(DENVER, DateTime.fromISO('2027-07-01T14:00:00Z'))).toBe('America/Denver (MDT)')
  })

  it('uses US abbreviations whatever the browser language', () => {
    const before = Settings.defaultLocale
    Settings.defaultLocale = 'fr-FR'
    try {
      expect(zoneLabel(CHICAGO, DateTime.fromISO('2026-12-08T14:00:00Z'))).toBe('America/Chicago (CST)')
    } finally {
      Settings.defaultLocale = before
    }
  })
})
