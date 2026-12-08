import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ANALYSIS } from '../../test/analysis'
import { MapLegend } from './MapLegend'
import { ROUTE_COLORS } from './risk'

function legend() {
  render(<MapLegend result={ANALYSIS} />)
  return within(screen.getByRole('region', { name: 'Map legend' }))
}

afterEach(() => vi.unstubAllGlobals())

describe('MapLegend', () => {
  it('is shown at once on a wide screen, with no button', () => {
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: query === '(min-width: 768px)' }))
    render(<MapLegend result={ANALYSIS} />)

    expect(screen.getByRole('region', { name: 'Map legend' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Legend' })).not.toBeInTheDocument()
  })

  it('waits behind a button on a phone, so the map stays in view', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false }))
    const user = userEvent.setup()
    render(<MapLegend result={ANALYSIS} />)
    const toggle = screen.getByRole('button', { name: 'Legend' })

    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('region', { name: 'Map legend' })).not.toBeInTheDocument()

    await user.click(toggle)
    const region = screen.getByRole('region', { name: 'Map legend' })
    expect(region).toBeVisible()
    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(toggle).toHaveAttribute('aria-controls', region.id)
    expect(within(region).getByText('No Travel')).toBeVisible()

    await user.click(toggle)
    expect(screen.queryByRole('region', { name: 'Map legend' })).not.toBeInTheDocument()
  })

  it('closes with Escape on a phone, the focus staying on its button', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false }))
    const user = userEvent.setup()
    render(<MapLegend result={ANALYSIS} />)
    const toggle = screen.getByRole('button', { name: 'Legend' })

    await user.tab()
    expect(toggle).toHaveFocus()
    await user.keyboard('{Enter}')
    expect(screen.getByRole('region', { name: 'Map legend' })).toBeVisible()

    await user.keyboard('{Escape}')
    expect(screen.queryByRole('region', { name: 'Map legend' })).not.toBeInTheDocument()
    expect(toggle).toHaveAttribute('aria-expanded', 'false')
    expect(toggle).toHaveFocus()
  })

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
