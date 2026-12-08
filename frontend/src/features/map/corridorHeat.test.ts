import { expression, latest } from '@maplibre/maplibre-gl-style-spec'
import type { ExpressionSpecification } from 'maplibre-gl'
import { describe, expect, it } from 'vitest'
import { CORRIDOR } from '../../test/analysis'
import type { Corridor } from '../../types/api'
import {
  HEAT_INTENSITY,
  HEAT_LEVELS,
  MAX_RADIUS_PX,
  corridorFeatures,
  heatColor,
  heatPaint,
  heatWeight,
  hourKey,
} from './corridorHeat'
import { RISK_STYLES } from './risk'

type HeatProperty = 'heatmap-weight' | 'heatmap-radius' | 'heatmap-opacity' | 'heatmap-color'
/** The style specification's entry for a property (typed loosely in the package's JSON). */
type PropertySpecification = Parameters<typeof expression.createPropertyExpression>[2]

/**
 * Evaluate a heatmap paint value the way MapLibre does when it draws. Parsing against
 * the property's own specification also checks the expression is valid there.
 */
function evaluate(
  property: HeatProperty,
  spec: ExpressionSpecification,
  { zoom = 0, properties = {}, density }: { zoom?: number; properties?: Record<string, unknown>; density?: number },
): unknown {
  const parsed = expression.createPropertyExpression(spec, `paint.${property}`, latest.paint_heatmap[property] as PropertySpecification)
  if (parsed.result !== 'success') throw new Error(parsed.value.map((error) => error.message).join('; '))
  return parsed.value.evaluate({ zoom, heatmapDensity: density }, { type: 1, properties })
}

/** A MapLibre colour (stored premultiplied by its alpha) as straight 0-255 RGB and alpha. */
function rgba(color: unknown): [number, number, number, number] {
  const { r, g, b, a } = color as { r: number; g: number; b: number; a: number }
  const straight = (channel: number) => (a === 0 ? 0 : Math.round((channel / a) * 255))
  return [straight(r), straight(g), straight(b), a]
}

function hex(hexColor: string): [number, number, number, number] {
  const value = Number.parseInt(hexColor.slice(1), 16)
  return [(value >> 16) & 255, (value >> 8) & 255, value & 255, 1]
}

describe('corridor heatmap data', () => {
  it('gives every point its risk score per hour, leaving out hours without a forecast', () => {
    const { features } = corridorFeatures(CORRIDOR)

    expect(features).toHaveLength(4)
    expect(features[0]?.geometry.coordinates).toEqual(CORRIDOR.points[0])
    expect(features[2]?.properties).toMatchObject({ h0: 4, h23: 4, h24: 3, h47: 3 })
    expect(features[3]?.properties).toMatchObject({ h0: 1, h29: 1 })
    expect(features[3]?.properties).not.toHaveProperty('h30') // no forecast from +30 h
    expect(Object.keys(features[0]!.properties)).toHaveLength(48) // every hour but +48 h
    expect(features[0]?.properties.h0).toBe(0) // Low is a score, not a missing value
  })

  it('has nothing to draw for a corridor that was left out', () => {
    const empty: Corridor = { ...CORRIDOR, points: [], risk_score: [], cell_size_deg: null }
    expect(corridorFeatures(empty).features).toEqual([])
  })

  it('names hours h0 to h48', () => {
    expect(hourKey(0)).toBe('h0')
    expect(hourKey(48)).toBe('h48')
  })
})

describe('corridor heatmap paint', () => {
  it.each(HEAT_LEVELS.map(({ score, label }) => [label, score] as const))(
    'counts, in the %s band, only the points at that level or above at the chosen hour',
    (_, level) => {
      for (const score of [0, 1, 2, 3, 4]) {
        const weight = evaluate('heatmap-weight', heatWeight(6, level), { properties: { h6: score, h7: 4 } })
        expect(weight).toBe(score >= level ? 1 : 0)
      }
    },
  )

  it('leaves a point without a forecast at that hour out of every band, Low included', () => {
    for (const { score } of HEAT_LEVELS) {
      expect(evaluate('heatmap-weight', heatWeight(30, score), { properties: { h29: 4 } })).toBe(0)
    }
  })

  it("paints each band in its own level's colour, solid where its points are and clear elsewhere", () => {
    for (const { score, label } of HEAT_LEVELS) {
      const color = heatColor(score)
      expect(rgba(evaluate('heatmap-color', color, { density: 0 }))[3]).toBe(0)
      expect(rgba(evaluate('heatmap-color', color, { density: 0.3 }))[3]).toBe(0)
      expect(rgba(evaluate('heatmap-color', color, { density: 0.6 }))).toEqual(hex(RISK_STYLES[label].color))
      expect(rgba(evaluate('heatmap-color', color, { density: 1 }))).toEqual(hex(RISK_STYLES[label].color))
      // The edge fades the band's own colour, never through grey or another level.
      const [r, g, b] = rgba(evaluate('heatmap-color', color, { density: 0.45 }))
      expect([r, g, b]).toEqual(hex(RISK_STYLES[label].color).slice(0, 3))
    }
  })

  it('refuses a level that does not exist', () => {
    expect(() => heatColor(5)).toThrow(RangeError)
  })

  it('joins a run of points into one band, and ends it about half a step past the last', () => {
    // MapLibre's kernel at distance d, for a radius r (in the same unit).
    const kernel = (d: number, r: number) => HEAT_INTENSITY * 0.3989 * Math.exp(-4.5 * (d / r) ** 2)
    const radius = (evaluate('heatmap-radius', heatPaint({ ...CORRIDOR, points: [[-100, 0]] }).radius, { zoom: 0 }) as number)
    const step = (0.2 * 512) / 360 // the samples' spacing at the equator, in px at zoom 0
    const solid = (density: number) => rgba(evaluate('heatmap-color', heatColor(2), { density }))[3] === 1

    expect(kernel(0, radius)).toBeCloseTo(1) // an isolated point is solid at its centre
    expect(solid(kernel(step / 2, radius) * 2)).toBe(true) // between two neighbours
    expect(solid(kernel(step * 0.4, radius))).toBe(true) // just inside the edge
    expect(solid(kernel(step * 0.75, radius))).toBe(false) // a step's worth further out
  })

  it('ties the radius to the grid: 1.3 times the spacing in pixels, doubling with each zoom', () => {
    // 0.2° of latitude at about 40° N, on 512 px tiles.
    const corridor: Corridor = { ...CORRIDOR, points: [[-100, 40]], cell_size_deg: 0.2 }
    const { radius } = heatPaint(corridor)
    const atZoom0 = (1.3 * 0.2 * 512) / 360 / Math.cos((40 * Math.PI) / 180)

    expect(evaluate('heatmap-radius', radius, { zoom: 0 })).toBeCloseTo(atZoom0)
    expect(evaluate('heatmap-radius', radius, { zoom: 6 })).toBeCloseTo(atZoom0 * 64)
    expect(evaluate('heatmap-radius', radius, { zoom: 18 })).toBe(MAX_RADIUS_PX)
  })

  it('draws a coarser grid with a wider radius, and never narrower than the samples', () => {
    const at = (cell: number | null) =>
      evaluate('heatmap-radius', heatPaint({ ...CORRIDOR, points: [[-100, 40]], cell_size_deg: cell }).radius, { zoom: 5 }) as number

    expect(at(1.0)).toBeCloseTo(at(0.2) * 5)
    expect(at(0.1)).toBe(at(0.2)) // samples are about 0.2° apart, whatever the grid
    expect(at(null)).toBe(at(0.2))
  })

  it('gives a corridor without points a usable radius, not NaN', () => {
    const { radius, opacity } = heatPaint({ ...CORRIDOR, points: [], risk_score: [], cell_size_deg: null })
    const numbers = (expression: unknown[]) => expression.filter((part) => typeof part === 'number')

    // A NaN stop would still evaluate to a number at some zooms, so check every stop.
    expect(numbers(radius).every(Number.isFinite)).toBe(true)
    expect(numbers(opacity(0)).every(Number.isFinite)).toBe(true)
  })

  it('fades every band once the radius stops growing', () => {
    const { opacity, radius } = heatPaint({ ...CORRIDOR, cell_size_deg: 1.0 })
    const zoomAtMax = [...Array(220).keys()].map((i) => i / 10).find((zoom) => evaluate('heatmap-radius', radius, { zoom }) === MAX_RADIUS_PX)!

    for (const { score, opacity: full } of HEAT_LEVELS) {
      expect(evaluate('heatmap-opacity', opacity(score), { zoom: 3 })).toBe(full)
      expect(evaluate('heatmap-opacity', opacity(score), { zoom: zoomAtMax })).toBeCloseTo(full, 1)
      expect(evaluate('heatmap-opacity', opacity(score), { zoom: zoomAtMax + 2 })).toBeCloseTo(full / 4)
    }
  })

  it('tints Low faintly and draws the levels that need attention strongly', () => {
    const opacityOf = Object.fromEntries(HEAT_LEVELS.map(({ label, opacity }) => [label, opacity]))
    expect(opacityOf.Low).toBeLessThan(0.5)
    for (const label of ['Moderate', 'High', 'Severe', 'No Travel']) expect(opacityOf[label]).toBeGreaterThanOrEqual(0.8)
    expect(() => heatPaint(CORRIDOR).opacity(7)).toThrow(RangeError)
  })
})
