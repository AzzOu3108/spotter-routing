import { describe, expect, it } from 'vitest'
import { haversineMiles } from './geo'

describe('haversineMiles', () => {
  it('matches the backend for Chicago to Denver', () => {
    // backend: haversine_miles(LatLon(41.8781, -87.6298), LatLon(39.7392, -104.9903))
    expect(haversineMiles({ lat: 41.8781, lon: -87.6298 }, { lat: 39.7392, lon: -104.9903 })).toBeCloseTo(
      918.2039244031073,
      6,
    )
  })

  it('measures short north-south steps like the backend', () => {
    expect(
      haversineMiles({ lat: 39.7392, lon: -104.9903 }, { lat: 39.7392 + 0.0144, lon: -104.9903 }),
    ).toBeCloseTo(0.9949452418895585, 9)
  })

  it('is zero for the same place and symmetric', () => {
    const a = { lat: 35.1, lon: -90.0 }
    const b = { lat: 36.2, lon: -86.8 }
    expect(haversineMiles(a, a)).toBe(0)
    expect(haversineMiles(a, b)).toBeCloseTo(haversineMiles(b, a), 12)
  })
})
