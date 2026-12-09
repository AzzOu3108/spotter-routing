import { render, screen, within } from '@testing-library/react'
import { describe, expect, it, onTestFinished, vi } from 'vitest'
import { ANALYSIS, withRoutes } from '../../test/analysis'
import type { AnalyzeTripResponse, Warning } from '../../types/api'
import { RouteResults } from './RouteResults'

const FEWER: Warning = {
  code: 'fewer_routes',
  severity: 'warning',
  message: 'Only 1 route option available; no other distinct truck route was found',
}
const LONG: Warning = {
  code: 'driving_limit',
  severity: 'info',
  message: 'Route 1 needs more than 11 hours of driving.',
}
const UNSAFE: Warning = {
  code: 'all_routes_no_travel',
  severity: 'danger',
  message: 'Every route crosses No Travel conditions at the expected arrival times.',
}
const NO_WEATHER: Warning = { code: 'weather_unavailable', severity: 'danger', message: 'The weather service failed.' }

function show(result: AnalyzeTripResponse | null, status: 'idle' | 'running' | 'success' | 'failed' = 'success') {
  return render(<RouteResults status={status} result={result} selectedRouteId="route_1" onSelectRoute={vi.fn()} />)
}

function banner() {
  return screen.getByRole('region', { name: /^Recommended:/ })
}

describe('RouteResults', () => {
  it('explains what to do before the first analysis', () => {
    show(null, 'idle')

    expect(screen.getByText(/Pick an origin and a destination, then compare routes/)).toBeVisible()
    expect(screen.queryByRole('region', { name: 'Analysis result' })).not.toBeInTheDocument()
  })

  it.each(['running', 'failed'] as const)('shows nothing while %s: the form shows progress and errors', (status) => {
    show(null, status)

    expect(screen.queryByText(/Pick an origin/)).not.toBeInTheDocument()
    expect(screen.getByRole('status')).toBeEmptyDOMElement()
  })

  it("names the recommended route and gives the backend's reason word for word", () => {
    show(ANALYSIS)

    expect(banner()).toHaveTextContent('Recommended: Route 1')
    expect(banner()).toHaveTextContent('Fewest miles in high-risk weather.')
    expect(banner()).not.toHaveTextContent('No safe route')
    expect(screen.getByRole('status')).toHaveTextContent('3 route options compared. Recommended: Route 1.')
    expect(screen.getAllByRole('button', { pressed: false })).toHaveLength(2)
  })

  it("names the API's recommendation, not the first route in the list", () => {
    show({ ...ANALYSIS, recommendation: { route_id: 'route_2', label: 'Route 2', reason: 'Fewer severe miles.' } })

    expect(banner()).toHaveTextContent('Recommended: Route 2')
  })

  it('has no comparison for a single route', () => {
    show({
      ...withRoutes(1),
      recommendation: { ...ANALYSIS.recommendation, reason: 'Only one route available' },
      warnings: [FEWER],
    })

    expect(banner()).toHaveTextContent('Only one route available')
    expect(screen.getByRole('status')).toHaveTextContent('1 route option compared.')
    expect(within(screen.getByRole('list', { name: 'Warnings' })).getByText(FEWER.message)).toBeVisible()
  })

  it('says plainly when every route is unsafe, in the banner only', () => {
    show({ ...ANALYSIS, warnings: [LONG, UNSAFE] })

    expect(banner()).toHaveTextContent('No safe route for this departure')
    expect(banner()).toHaveTextContent(UNSAFE.message)
    expect(banner()).toHaveTextContent('Recommended: Route 1')
    expect(screen.getByRole('list', { name: 'Warnings' })).not.toHaveTextContent(UNSAFE.message)
  })

  it('lists the warnings most serious first, naming the severity in words', () => {
    show({ ...ANALYSIS, warnings: [LONG, FEWER, NO_WEATHER] })

    const items = within(screen.getByRole('list', { name: 'Warnings' })).getAllByRole('listitem')
    expect(items.map((item) => item.textContent)).toEqual([
      `Danger: ${NO_WEATHER.message}`,
      `Warning: ${FEWER.message}`,
      `Note: ${LONG.message}`,
    ])
  })

  it('has no warning list without warnings', () => {
    show(ANALYSIS)

    expect(screen.queryByRole('list', { name: 'Warnings' })).not.toBeInTheDocument()
  })

  it('explains the ranking order, with No Travel marked as a decision', () => {
    show(ANALYSIS)

    const rules = screen.getByText('How ranking works').closest('details')!
    expect(within(rules).getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      'Fewest No Travel miles (an implementation decision: safety first)',
      'Fewest Severe miles',
      'Fewest High miles',
      'Lowest average risk (0 Low to 4 No Travel)',
      'Shortest travel time',
    ])
  })

  it('brings each new result into view', () => {
    // jsdom has no scrolling; define it for this test only.
    const scroll = vi.fn()
    Object.defineProperty(Element.prototype, 'scrollIntoView', { value: scroll, configurable: true })
    onTestFinished(() => {
      delete (Element.prototype as Partial<Element>).scrollIntoView
    })
    const view = show(ANALYSIS)
    expect(scroll).toHaveBeenCalledTimes(1)
    expect(scroll.mock.contexts[0]).toBe(banner())

    view.rerender(<RouteResults status="success" result={ANALYSIS} selectedRouteId="route_2" onSelectRoute={vi.fn()} />)
    expect(scroll).toHaveBeenCalledTimes(1) // selecting a route does not scroll

    view.rerender(
      <RouteResults status="success" result={withRoutes(2)} selectedRouteId="route_1" onSelectRoute={vi.fn()} />,
    )
    expect(scroll).toHaveBeenCalledTimes(2)
  })

  it('scrolls smoothly, or jumps when the user prefers reduced motion', () => {
    const scroll = vi.fn()
    Object.defineProperty(Element.prototype, 'scrollIntoView', { value: scroll, configurable: true })
    onTestFinished(() => {
      delete (Element.prototype as Partial<Element>).scrollIntoView
      vi.unstubAllGlobals()
    })

    const view = show(ANALYSIS)
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: query === '(prefers-reduced-motion: reduce)' }))
    view.rerender(<RouteResults status="success" result={withRoutes(2)} selectedRouteId="route_1" onSelectRoute={vi.fn()} />)

    expect(scroll.mock.calls).toEqual([[{ block: 'start', behavior: 'smooth' }], [{ block: 'start', behavior: 'auto' }]])
  })
})
