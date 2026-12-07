import { render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it, vi } from 'vitest'
import { ROUTE_1, ROUTE_2, ROUTE_3 } from '../../test/analysis'
import type { Route, RouteSummary } from '../../types/api'
import { ROUTE_COLORS } from '../map/risk'
import { RouteCards } from './RouteCards'

function variant(route: Route, changes: Partial<Route> = {}, summary: Partial<RouteSummary> = {}): Route {
  return { ...route, ...changes, summary: { ...route.summary, ...summary } }
}

function cards(routes: Route[], selectedRouteId: string | null = null, onSelectRoute = vi.fn()) {
  render(<RouteCards routes={routes} selectedRouteId={selectedRouteId} onSelectRoute={onSelectRoute} />)
  return { onSelectRoute, buttons: within(screen.getByRole('list', { name: 'Route options' })).getAllByRole('button') }
}

function badgesOf(card: HTMLElement): string[] {
  const badgeTexts = [
    'Recommended',
    'Unsafe: No Travel segments',
    'Incomplete forecast',
    'Via-point alternative',
    'DEV FIXTURE',
  ]
  return badgeTexts.filter((text) => within(card).queryByText(text, { exact: true }) !== null)
}

/** jsdom reports inline colours as rgb(). */
function rgb(hex: string): string {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16))
  return `rgb(${r}, ${g}, ${b})`
}

describe('RouteCards', () => {
  it('lists the routes best first, each keeping its map colour', () => {
    // The provider's order is 1, 2, 3; the ranking put Route 3 first.
    const routes = [
      variant(ROUTE_1, { rank: 2, recommended: false }),
      variant(ROUTE_2, { rank: 3 }),
      variant(ROUTE_3, { rank: 1, recommended: true }),
    ]
    const { buttons } = cards(routes)

    expect(buttons.map((b) => within(b).getByText(/^Route \d$/).textContent)).toEqual(['Route 3', 'Route 1', 'Route 2'])
    expect(badgesOf(buttons[0]!)).toEqual(['Recommended'])
    const swatches = buttons.map((b) => (b.querySelector('[aria-hidden]') as HTMLElement).style.backgroundColor)
    expect(swatches).toEqual([rgb(ROUTE_COLORS[2]), rgb(ROUTE_COLORS[0]), rgb(ROUTE_COLORS[1])])
  })

  it('shows the numbers exactly as the API gives them', () => {
    const route = variant(
      ROUTE_1,
      // The provider's distance is unrounded; the card shows the summary's ranked miles.
      { duration_seconds: 61_530, distance_miles: 1005.87 },
      {
        total_miles: 1003.2,
        no_travel_miles: 12.5,
        has_no_travel: true,
        severe_miles: 0.1,
        high_miles: 230.4,
        average_risk_score: 1.3,
        forecast_coverage_pct: 97.5,
      },
    )
    const [card] = cards([route]).buttons

    expect(card).toHaveTextContent('1,003.2 mi · 17 h 6 min')
    expect(card).toHaveAccessibleName('Route 1')
    expect(card).toHaveAccessibleDescription(
      '1,003.2 mi, 17 h 6 min. Recommended Unsafe: No Travel segments No Travel 12.5 mi Severe 0.1 mi High 230.4 mi Average risk 1.3 / 4 Forecast 97.5%',
    )
  })

  it('says "No forecast" for a route without any forecast, never a zero risk', () => {
    const route = variant(ROUTE_1, {}, { average_risk_score: null, forecast_coverage_pct: 0, incomplete: true })
    const [card] = cards([route]).buttons

    expect(card).toHaveAccessibleDescription(/Average risk No forecast Forecast 0%$/)
  })

  it.each([
    [{ recommended: false }, {}, []],
    [{ recommended: true }, {}, ['Recommended']],
    [{ recommended: false }, { has_no_travel: true }, ['Unsafe: No Travel segments']],
    [{ recommended: false }, { incomplete: true }, ['Incomplete forecast']],
    [{ recommended: false, source: 'via_point_alternative' }, {}, ['Via-point alternative']],
    [{ recommended: false, source: 'dev_fixture' }, {}, ['DEV FIXTURE']],
    [
      { recommended: true, source: 'dev_fixture' },
      { has_no_travel: true, incomplete: true },
      ['Recommended', 'Unsafe: No Travel segments', 'Incomplete forecast', 'DEV FIXTURE'],
    ],
  ] as const)('shows badges exactly for the flags set: %j %j', (changes, summary, expected) => {
    const [card] = cards([variant(ROUTE_1, changes, summary)]).buttons

    expect(badgesOf(card!)).toEqual(expected)
  })

  it('marks the selected route, and selects a route when its card is clicked', async () => {
    const { buttons, onSelectRoute } = cards([ROUTE_1, ROUTE_2, ROUTE_3], 'route_2')

    expect(buttons.map((b) => b.getAttribute('aria-pressed'))).toEqual(['false', 'true', 'false'])
    await userEvent.click(buttons[2]!)

    expect(onSelectRoute).toHaveBeenCalledWith('route_3')
  })
})
