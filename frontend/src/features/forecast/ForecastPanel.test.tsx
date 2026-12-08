import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ANALYSIS, CORRIDOR, ROUTE_1, ROUTE_2, ROUTE_3 } from '../../test/analysis'
import type { AnalyzeTripResponse } from '../../types/api'
import { ForecastPanel, NoForecastNotice } from './ForecastPanel'
import { createForecastHour } from './forecastHour'

function setup(result: AnalyzeTripResponse = ANALYSIS) {
  const forecastHour = createForecastHour()
  render(
    <>
      <ForecastPanel result={result} forecastHour={forecastHour} />
      <NoForecastNotice result={result} forecastHour={forecastHour} />
    </>,
  )
  const slider = screen.getByRole('slider', { name: /Hours after departure/ })
  const slideTo = (hour: number) => fireEvent.change(slider, { target: { value: String(hour) } })
  return { forecastHour, slider, slideTo }
}

function truckLines() {
  return within(screen.getByRole('list', { name: 'Trucks at this hour' }))
    .getAllByRole('listitem')
    .map((item) => item.textContent)
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('ForecastPanel', () => {
  it('starts at departure, with the time in the origin zone', () => {
    const { slider } = setup()

    expect(screen.getByRole('region', { name: 'Weather along the corridor' })).toBeVisible()
    expect(slider).toHaveValue('0')
    expect(slider).toHaveAttribute('min', '0')
    expect(slider).toHaveAttribute('max', '48')
    expect(slider).toHaveAttribute('step', '1')
    expect(slider).toHaveAttribute('aria-valuetext', '+0 h · Tue, Dec 8, 8:00 AM MST')
    expect(screen.getByText('+0 h · Tue, Dec 8, 8:00 AM MST')).toBeVisible()
    expect(truckLines()).toEqual(['Route 1: at the start', 'Route 2: at the start', 'Route 3: at the start'])
  })

  it('moves the hour for the map when the slider moves', () => {
    const { forecastHour, slider, slideTo } = setup()

    slideTo(24)

    expect(forecastHour.get()).toBe(24)
    expect(slider).toHaveAttribute('aria-valuetext', '+24 h · Wed, Dec 9, 8:00 AM MST')
  })

  it('follows the hour when it changes elsewhere', () => {
    const { forecastHour, slider } = setup()

    act(() => forecastHour.set(5))

    expect(slider).toHaveValue('5')
  })

  it('says where each truck is, in ranked order, and when it has arrived', () => {
    const reranked: AnalyzeTripResponse = { ...ANALYSIS, routes: [{ ...ROUTE_1, rank: 3 }, { ...ROUTE_2, rank: 1 }, { ...ROUTE_3, rank: 2 }] }
    const { slideTo } = setup(reranked)

    slideTo(7)
    expect(truckLines()).toEqual([
      `Route 2: ${ROUTE_2.positions_by_hour[7]!.distance_from_start_miles.toFixed(1)} mi from the start`,
      `Route 3: ${ROUTE_3.positions_by_hour[7]!.distance_from_start_miles.toFixed(1)} mi from the start`,
      `Route 1: ${ROUTE_1.positions_by_hour[7]!.distance_from_start_miles.toFixed(1)} mi from the start`,
    ])

    slideTo(14) // the routes take 14.2 h to 14.7 h
    expect(truckLines().filter((line) => line?.endsWith('arrived'))).toEqual([])
    slideTo(15)
    expect(truckLines()).toEqual(['Route 2: arrived', 'Route 3: arrived', 'Route 1: arrived'])
  })

  it('says how many points have no forecast at the hour, and when none has one', () => {
    const { slideTo } = setup()
    expect(screen.queryByText(/no forecast at this hour|No forecast available/)).not.toBeInTheDocument()

    slideTo(30)
    expect(screen.getByText('1 of 4 corridor points has no forecast at this hour.')).toBeVisible()
    expect(screen.queryByText(/No forecast available at \+/)).not.toBeInTheDocument()

    slideTo(48)
    expect(screen.getByText('No forecast available at this hour.')).toBeVisible()
    expect(screen.queryByText(/corridor points/)).not.toBeInTheDocument()
    // Also over the map, so the blank corridor is not read as "no risk".
    expect(screen.getByText('No forecast available at +48 h')).toBeVisible()
  })

  it('counts several missing points in the plural', () => {
    const missingTwo = { ...CORRIDOR, risk_score: CORRIDOR.risk_score.map((row, i) => (i < 2 ? row.map(() => null) : row)) }
    setup({ ...ANALYSIS, corridor: missingTwo })

    expect(screen.getByText('2 of 4 corridor points have no forecast at this hour.')).toBeVisible()
  })

  it('announces the notes with the slider', () => {
    const { slider, slideTo } = setup()
    slideTo(48)

    expect(slider).toHaveAccessibleDescription(expect.stringContaining('No forecast available at this hour.'))
  })

  it('explains the colours with the backend legend, and that the ranking does not change', () => {
    setup()

    expect(screen.getByText(new RegExp(`^${escape(CORRIDOR.legend)}\\.`))).toHaveTextContent(
      'Each band shows the highest level among the nearby sample points; its edges are smoothed for display, not measured.',
    )
    expect(
      screen.getByText(
        "Route ranking and checkpoint risks use each checkpoint's ETA forecast and don't change with this slider.",
      ),
    ).toBeVisible()
  })

  it('names the forecast hour when the departure is not on the hour', () => {
    const { slider } = setup({ ...ANALYSIS, trip: { ...ANALYSIS.trip, departure_time: '2026-12-08T08:15:00-07:00' } })

    expect(screen.getByText('+0 h · Tue, Dec 8, 8:15 AM MST')).toBeVisible()
    expect(screen.getByText('Weather shown for the hour from 8:00 AM MST.')).toBeVisible()
    expect(slider).toHaveAccessibleDescription(expect.stringContaining('Weather shown for the hour from 8:00 AM MST.'))
    // It changes with every step, so it is not announced again: the slider's value says the hour.
    expect(screen.getByText('Weather shown for the hour from 8:00 AM MST.').closest('[aria-live]')).toBeNull()
  })

  it('keeps the slider name fixed, the time being its value', () => {
    const { slider, slideTo } = setup()
    slideTo(6)

    expect(slider).toHaveAccessibleName('Hours after departure')
    expect(slider).toHaveAttribute('aria-valuetext', '+6 h · Tue, Dec 8, 2:00 PM MST')
  })

  it('does not name the forecast hour when the departure is on the hour', () => {
    setup()
    expect(screen.queryByText(/Weather shown for the hour/)).not.toBeInTheDocument()
  })

  it('says when the trip has no corridor, and still moves the trucks', () => {
    const { slideTo } = setup({ ...ANALYSIS, corridor: { ...CORRIDOR, points: [], risk_score: [], cell_size_deg: null } })

    expect(
      screen.getByText('No weather heatmap for this trip: it was left out to stay within the weather request limit.'),
    ).toBeVisible()
    expect(screen.queryByText(new RegExp(escape(CORRIDOR.legend)))).not.toBeInTheDocument()
    expect(screen.queryByText(/No forecast available/)).not.toBeInTheDocument()

    slideTo(48)
    expect(screen.queryByText(/No forecast available/)).not.toBeInTheDocument()
    slideTo(15)
    expect(truckLines()).toContain('Route 1: arrived')
  })

  it('shows the trucks and the colours at once on a wide screen, and hides them on request', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: query === '(min-width: 768px)' }))
    const user = userEvent.setup()
    setup()
    const toggle = screen.getByRole('button', { name: 'Hide details' })

    expect(toggle).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByRole('list', { name: 'Trucks at this hour' })).toBeVisible()
    expect(screen.getByRole('list', { name: 'Heatmap colours' })).toBeVisible()

    await user.click(toggle)
    expect(screen.getByRole('button', { name: 'Show details' })).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('list', { name: 'Trucks at this hour' })).not.toBeInTheDocument()
  })

  it('keeps the map in view on a phone: details start hidden, the slider and notes do not', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false }))
    const user = userEvent.setup()
    const { slider, slideTo } = setup()

    expect(screen.getByRole('button', { name: 'Show details' })).toHaveAttribute('aria-expanded', 'false')
    expect(screen.queryByRole('list', { name: 'Trucks at this hour' })).not.toBeInTheDocument()
    expect(slider).toBeVisible()
    slideTo(30)
    expect(screen.getByText('1 of 4 corridor points has no forecast at this hour.')).toBeVisible()
    // The note on what the slider does not change waits with the details.
    expect(screen.queryByText(/don't change with this slider/)).not.toBeVisible()

    await user.click(screen.getByRole('button', { name: 'Show details' }))
    expect(screen.getByRole('list', { name: 'Trucks at this hour' })).toBeVisible()
    expect(screen.getByText(/don't change with this slider/)).toBeVisible()
  })

  it('keeps the note on what the slider does not change in view on a wide screen, details or not', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: query === '(min-width: 768px)' }))
    const user = userEvent.setup()
    setup()

    await user.click(screen.getByRole('button', { name: 'Hide details' }))
    expect(screen.getByText(/don't change with this slider/)).toBeVisible()
  })
})

function escape(text: string): string {
  return text.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}
