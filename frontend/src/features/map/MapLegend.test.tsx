import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { ANALYSIS } from '../../test/analysis'
import { MapLegend } from './MapLegend'
import { ROUTE_COLORS } from './risk'

function legend() {
  render(<MapLegend result={ANALYSIS} />)
  return within(screen.getByRole('region', { name: 'Map legend' }))
}

describe('MapLegend', () => {
  it('names every risk level in words, Unknown as "No forecast"', () => {
    const items = legend()
      .getAllByRole('list')[0]!
      .querySelectorAll('li')

    expect([...items].map((item) => item.textContent)).toEqual([
      'Low',
      'Moderate',
      'High',
      'Severe',
      'No Travel',
      'No forecast',
    ])
  })

  it('lists the routes in their map colours and marks the recommended one', () => {
    const items = [...legend().getAllByRole('list')[1]!.querySelectorAll('li')]

    expect(items.map((item) => item.textContent)).toEqual(['Route 1(recommended)', 'Route 2', 'Route 3'])
    expect(items.map((item) => (item.firstElementChild as HTMLElement).style.backgroundColor)).toEqual(
      ROUTE_COLORS.map(rgb),
    )
  })
})

/** jsdom reports inline colours as rgb(). */
function rgb(hex: string): string {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))
  return `rgb(${r}, ${g}, ${b})`
}
