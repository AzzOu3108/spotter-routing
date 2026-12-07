import { describe, expect, it } from 'vitest'
import { ANALYSIS, withRoutes } from '../../test/analysis'
import { overlayData } from './overlayData'
import { RISK_COLOR_EXPRESSION, RISK_LEVELS, RISK_STYLES, ROUTE_COLORS, routeColor, riskText } from './risk'

describe('overlayData', () => {
  const data = overlayData(ANALYSIS)

  it('has one line per route in [lon, lat] order with its identity colour', () => {
    expect(data.routes.features.map((f) => f.properties)).toEqual([
      { route_id: 'route_1', label: 'Route 1', color: ROUTE_COLORS[0] },
      { route_id: 'route_2', label: 'Route 2', color: ROUTE_COLORS[1] },
      { route_id: 'route_3', label: 'Route 3', color: ROUTE_COLORS[2] },
    ])
    expect(data.routes.features[0]!.geometry.coordinates[0]).toEqual([-104.9903, 39.7392])
  })

  it('has every checkpoint with its route, overall risk and 1-based number', () => {
    const route1 = data.checkpoints.features.filter((f) => f.properties.route_id === 'route_1')

    expect(data.checkpoints.features).toHaveLength(9)
    expect(route1.map((f) => f.properties)).toEqual([
      { route_id: 'route_1', checkpoint_id: 'route_1_cp_000', risk: 'Low', is_endpoint: true, label: '1' },
      { route_id: 'route_1', checkpoint_id: 'route_1_cp_001', risk: 'High', is_endpoint: false, label: '2' },
      { route_id: 'route_1', checkpoint_id: 'route_1_cp_002', risk: 'No Travel', is_endpoint: false, label: '3' },
      { route_id: 'route_1', checkpoint_id: 'route_1_cp_003', risk: 'Unknown', is_endpoint: true, label: '4' },
    ])
    expect(route1[1]!.geometry.coordinates).toEqual([-100.0, 40.8])
  })

  it('bounds every route, not just the recommended one', () => {
    expect(data.bounds).toEqual([
      [-104.9903, 38.6],
      [-87.6298, 44.9],
    ])
    expect(overlayData(withRoutes(1)).bounds).toEqual([
      [-104.9903, 39.7392],
      [-87.6298, 41.8781],
    ])
  })
})

describe('risk styles', () => {
  it('lists the six levels in legend order', () => {
    expect(RISK_LEVELS).toEqual(['Low', 'Moderate', 'High', 'Severe', 'No Travel', 'Unknown'])
  })

  it('colours each level on the map as in the legend, and anything else as Unknown', () => {
    const [, , ...pairs] = RISK_COLOR_EXPRESSION as unknown as string[]
    const fallback = pairs.pop()
    const mapping = Object.fromEntries(Array.from({ length: pairs.length / 2 }, (_, i) => [pairs[2 * i], pairs[2 * i + 1]]))

    for (const level of RISK_LEVELS.filter((l) => l !== 'Unknown')) expect(mapping[level]).toBe(RISK_STYLES[level].color)
    expect(fallback).toBe(RISK_STYLES.Unknown.color)
  })

  it('gives every level its own colour, apart from the route colours', () => {
    const riskColors = RISK_LEVELS.map((level) => RISK_STYLES[level].color)
    expect(new Set(riskColors).size).toBe(6)
    for (const color of ROUTE_COLORS) expect(riskColors).not.toContain(color)
  })

  it('says "No forecast" for Unknown, never a level', () => {
    expect(riskText('Unknown')).toBe('No forecast')
    expect(riskText('No Travel')).toBe('No Travel')
  })

  it('repeats the route colours after three routes', () => {
    expect(routeColor(0)).toBe(ROUTE_COLORS[0])
    expect(routeColor(3)).toBe(ROUTE_COLORS[0])
  })
})
