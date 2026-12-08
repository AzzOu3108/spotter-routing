import { describe, expect, it } from 'vitest'
import {
  NO_FORECAST,
  formatDuration,
  formatEta,
  formatHour,
  formatHoursAfter,
  formatMiles,
  formatPercent,
  formatRate,
  formatRiskScore,
  formatSpeed,
} from './format'

describe('result formatting', () => {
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

  it('shows a slider time as hours after departure and the clock time in the origin zone', () => {
    expect(formatHoursAfter('2026-12-08T08:00:00-07:00', 0, 'America/Denver')).toBe('+0 h · Tue, Dec 8, 8:00 AM MST')
    expect(formatHoursAfter('2026-12-08T08:00:00-07:00', 6, 'America/Denver')).toBe('+6 h · Tue, Dec 8, 2:00 PM MST')
    expect(formatHoursAfter('2026-12-08T08:00:00-07:00', 48, 'America/Chicago')).toBe('+48 h · Thu, Dec 10, 9:00 AM CST')
  })

  it('adds real hours across a daylight-saving change', () => {
    // 24 h after noon on the Saturday is 1 PM on the Sunday: clocks moved forward that night.
    expect(formatHoursAfter('2027-03-13T12:00:00-07:00', 24, 'America/Denver')).toBe('+24 h · Sun, Mar 14, 1:00 PM MDT')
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
    expect(formatRiskScore(null)).toBe('No forecast')
  })

  it.each([
    [0, 'under a minute'],
    [29, 'under a minute'],
    [30, '1 min'], // half a minute rounds up, as in the backend's reason
    [59 * 60, '59 min'],
    [3600, '1 h'],
    [9060, '2 h 31 min'],
    [61_530, '17 h 6 min'],
  ])('writes %i seconds of travel as "%s", like the recommendation reason', (seconds, text) => {
    expect(formatDuration(seconds)).toBe(text)
  })

  it('shows the average risk and the coverage at the backend precision', () => {
    expect(formatRiskScore(0)).toBe('0.0 / 4')
    expect(formatRiskScore(1.3)).toBe('1.3 / 4')
    expect(formatPercent(100)).toBe('100%')
    expect(formatPercent(97.5)).toBe('97.5%')
    expect(formatPercent(0)).toBe('0%')
  })
})
