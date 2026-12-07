import { describe, expect, it } from 'vitest'
import { NO_FORECAST, formatEta, formatHour, formatMiles, formatRate, formatSpeed } from './format'

describe('checkpoint formatting', () => {
  it('shows an ETA in the origin time zone', () => {
    expect(formatEta('2026-12-08T12:20:00-07:00', 'America/Denver')).toBe('Tue, Dec 8, 12:20 PM MST')
    // The same instant for a Chicago origin.
    expect(formatEta('2026-12-08T12:20:00-07:00', 'America/Chicago')).toBe('Tue, Dec 8, 1:20 PM CST')
  })

  it('uses the zone offset at the ETA, across a daylight-saving change', () => {
    // Departed in standard time, arrives after clocks moved forward.
    expect(formatEta('2027-03-14T05:30:00-07:00', 'America/Denver')).toBe('Sun, Mar 14, 6:30 AM MDT')
  })

  it('shows a UTC forecast hour in the origin time zone', () => {
    expect(formatHour('2026-12-08T19:00:00Z', 'America/Denver')).toBe('12:00 PM MST')
    expect(formatHour('2026-12-08T20:00:00Z', 'America/Chicago')).toBe('2:00 PM CST')
  })

  it('rejects a time it cannot read', () => {
    expect(() => formatHour('not a time', 'America/Denver')).toThrow('Invalid time')
  })

  it('formats miles, speeds and rates with units', () => {
    expect(formatMiles(0)).toBe('0.0 mi')
    expect(formatMiles(1003.25)).toBe('1,003.3 mi')
    expect(formatSpeed(41.3)).toBe('41.3 mph')
    expect(formatSpeed(0)).toBe('0.0 mph')
    expect(formatRate(0.12)).toBe('0.12 in/hr')
    expect(formatRate(0)).toBe('0.00 in/hr')
  })

  it('says "No forecast" for a missing value, never zero', () => {
    expect(NO_FORECAST).toBe('No forecast')
    expect(formatSpeed(null)).toBe('No forecast')
    expect(formatRate(null)).toBe('No forecast')
  })
})
