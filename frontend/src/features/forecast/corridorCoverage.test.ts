import { describe, expect, it } from 'vitest'
import { CORRIDOR } from '../../test/analysis'
import { pointsWithoutForecast } from './corridorCoverage'

describe('pointsWithoutForecast', () => {
  it('counts the points without a forecast at each hour', () => {
    const missing = pointsWithoutForecast(CORRIDOR)

    expect(missing).toHaveLength(49)
    expect(missing[0]).toBe(0)
    expect(missing[29]).toBe(0)
    expect(missing[30]).toBe(1) // the fourth point's forecast ends
    expect(missing[47]).toBe(1)
    expect(missing[48]).toBe(4) // past the forecast data
  })

  it('treats a short row as missing, never as a score', () => {
    expect(pointsWithoutForecast({ ...CORRIDOR, risk_score: [[0, 1]], points: [[-100, 40]] })[5]).toBe(1)
  })

  it('has nothing to count without corridor points', () => {
    expect(pointsWithoutForecast({ ...CORRIDOR, points: [], risk_score: [] })).toEqual(Array(49).fill(0))
  })
})
