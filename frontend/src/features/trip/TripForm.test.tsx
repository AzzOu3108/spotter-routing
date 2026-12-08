import { fireEvent, render, screen } from '@testing-library/react'
import userEvent, { type UserEvent } from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type FetchHandler, callsTo, deferred, jsonResponse, stubFetch } from '../../test/api'
import { CHICAGO, DENVER, PHOENIX } from '../../test/places'
import { TripPanel } from './TripPanel'
import { useAnalysis } from './useAnalysis'

/** The panel with a stand-in for the results: these tests cover the form, not the cards. */
function Panel() {
  const analysis = useAnalysis()
  return (
    <TripPanel analysis={analysis}>
      {analysis.state.status === 'success' && (
        <section aria-label="Analysis result">Recommended: {analysis.state.result.recommendation.label}</section>
      )}
    </TripPanel>
  )
}

const RESULT = {
  recommendation: { route_id: 'route_2', label: 'Route 2', reason: 'Fewest miles in high-risk weather.' },
  routes: [{}, {}, {}],
}

const PLACES = [DENVER, CHICAGO, PHOENIX]

/** A plan with no weather requests: the browser fetches nothing. */
const EMPTY_PLAN = { url: 'https://api.open-meteo.com/v1/forecast', requests: [] }

/**
 * Geocode answers by name, health is up; `plan` answers the weather plan and `analyze`
 * the analysis.
 */
function backend(analyze: FetchHandler, plan: FetchHandler = () => jsonResponse(200, EMPTY_PLAN)) {
  return stubFetch((url, init) => {
    if (url.pathname === '/api/health/') return jsonResponse(200, { status: 'ok' })
    if (url.pathname === '/api/trips/weather-plan/') return plan(url, init)
    if (url.pathname === '/api/geocode/') {
      const q = url.searchParams.get('q')!.toLowerCase()
      return jsonResponse(200, { results: PLACES.filter((place) => place.label.toLowerCase().startsWith(q)) })
    }
    return analyze(url, init)
  })
}

async function pick(user: UserEvent, field: 'Origin' | 'Destination', typed: string) {
  await user.type(screen.getByRole('combobox', { name: field }), typed)
  await screen.findByRole('option')
  await user.keyboard('{ArrowDown}{Enter}')
}

function setDeparture(date: string, time: string) {
  fireEvent.change(screen.getByLabelText('Departure date'), { target: { value: date } })
  fireEvent.change(screen.getByLabelText('Departure time'), { target: { value: time } })
}

async function fillValidTrip(user: UserEvent) {
  await pick(user, 'Origin', 'Denv')
  await pick(user, 'Destination', 'Chic')
  setDeparture('2026-12-08', '08:00')
  await user.type(screen.getByLabelText('Load weight'), '35000')
}

beforeEach(() => {
  // Only the clock is fixed (12:00 in Denver); timers stay real for debouncing.
  vi.useFakeTimers({ toFake: ['Date'], shouldAdvanceTime: true })
  vi.setSystemTime(new Date('2026-12-07T19:00:00Z'))
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('TripForm', () => {
  it('sends the trip, shows the stages, then the result', async () => {
    const answer = deferred<Response>()
    const planned = deferred<Response>()
    const fetchMock = backend(
      () => answer.promise,
      () => planned.promise,
    )
    const user = userEvent.setup()
    render(<Panel />)

    expect(screen.getByLabelText('Departure date')).toBeDisabled()
    await pick(user, 'Origin', 'Denv')
    expect(screen.getByRole('combobox', { name: 'Origin' })).toHaveValue('Denver, CO')
    expect(screen.getByLabelText('Departure date')).toBeEnabled()
    expect(screen.getByLabelText('Departure date')).toHaveValue('2026-12-07')
    expect(screen.getByLabelText('Departure time')).toHaveValue('12:15')
    expect(screen.getByLabelText('Departure date')).toHaveAttribute('min', '2026-12-07')
    expect(screen.getByLabelText('Departure date')).toHaveAttribute('max', '2026-12-14')
    expect(screen.getByText('Times in America/Denver (MST)')).toBeVisible()

    await pick(user, 'Destination', 'Chic')
    setDeparture('2026-12-08', '08:00')
    await user.type(screen.getByLabelText('Load weight'), '35000')
    await user.tab()
    expect(screen.getByLabelText('Load weight')).toHaveValue('35,000')
    expect(screen.getByRole('radio', { name: '25 mi' })).toBeChecked()
    await user.click(screen.getByRole('radio', { name: '50 mi' }))

    await user.click(screen.getByRole('button', { name: 'Compare routes' }))

    const progress = screen.getByRole('status', { name: 'Analysis progress' })
    expect(progress).toHaveTextContent('Finding routes…')
    expect(screen.getByText(/Finding routes/)).toHaveAttribute('aria-current', 'step')
    expect(screen.getByRole('button', { name: 'Analyzing…' })).toBeDisabled()
    const trip = {
      origin: { label: 'Denver, CO', lat: 39.7392, lon: -104.9903 },
      destination: { label: 'Chicago, IL', lat: 41.8781, lon: -87.6298 },
      departure_time: '2026-12-08T08:00:00-07:00',
      load_weight_lb: 35000,
      checkpoint_interval_miles: 50,
      include_rest_breaks: false,
    }
    const [planCall] = callsTo(fetchMock, '/api/trips/weather-plan/')
    expect(JSON.parse(planCall!.init.body as string)).toEqual(trip)
    expect(callsTo(fetchMock, '/api/trips/analyze/')).toHaveLength(0)

    planned.resolve(jsonResponse(200, EMPTY_PLAN))
    expect(await screen.findByText(/Scoring risk/)).toHaveAttribute('aria-current', 'step')
    expect(screen.getByText(/Finding routes/)).toHaveTextContent('✓')
    const [call] = callsTo(fetchMock, '/api/trips/analyze/')
    expect(JSON.parse(call!.init.body as string)).toEqual({ ...trip, weather_forecasts: [] })

    answer.resolve(jsonResponse(200, RESULT))
    const result = await screen.findByRole('region', { name: 'Analysis result' })
    expect(result).toHaveTextContent('Recommended: Route 2')
    expect(screen.queryByRole('status', { name: 'Analysis progress' })).not.toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Compare routes' })).toBeEnabled()
  })

  it('submits with the keyboard alone', async () => {
    const fetchMock = backend(() => jsonResponse(200, RESULT))
    const user = userEvent.setup()
    render(<Panel />)

    await user.tab()
    expect(screen.getByRole('combobox', { name: 'Origin' })).toHaveFocus()
    await user.keyboard('Denv')
    await screen.findByRole('option')
    await user.keyboard('{ArrowDown}{Enter}')
    await user.tab()
    await user.keyboard('Chic')
    await screen.findByRole('option')
    await user.keyboard('{ArrowDown}{Enter}')
    await user.tab() // date
    await user.tab() // time
    await user.tab()
    expect(screen.getByLabelText('Load weight')).toHaveFocus()
    await user.keyboard('20000')
    await user.tab()
    expect(screen.getByRole('radio', { name: '25 mi' })).toHaveFocus()
    await user.keyboard('{ArrowRight}')
    expect(screen.getByRole('radio', { name: '50 mi' })).toBeChecked()
    await user.tab()
    const restBreaks = screen.getByRole('checkbox', { name: 'Include rest breaks' })
    expect(restBreaks).toHaveFocus()
    expect(restBreaks).not.toBeChecked()
    expect(restBreaks).toHaveAccessibleDescription(/approximation of the US hours-of-service rules, not a compliance plan/)
    await user.keyboard(' ')
    expect(restBreaks).toBeChecked()
    await user.tab()
    expect(screen.getByRole('button', { name: 'Compare routes' })).toHaveFocus()
    await user.keyboard('{Enter}')

    expect(await screen.findByRole('region', { name: 'Analysis result' })).toBeVisible()
    const trip = { departure_time: '2026-12-07T12:15:00-07:00', load_weight_lb: 20000, checkpoint_interval_miles: 50, include_rest_breaks: true }
    const plan = JSON.parse(callsTo(fetchMock, '/api/trips/weather-plan/')[0]!.init.body as string)
    expect(plan).toMatchObject(trip)
    const body = JSON.parse(callsTo(fetchMock, '/api/trips/analyze/')[0]!.init.body as string)
    expect(body).toMatchObject(trip)
  })

  it('does not send an incomplete trip, and moves the focus to the first problem', async () => {
    const fetchMock = backend(() => jsonResponse(200, RESULT))
    const user = userEvent.setup()
    render(<Panel />)

    await user.click(screen.getByRole('button', { name: 'Compare routes' }))

    const origin = screen.getByRole('combobox', { name: 'Origin' })
    expect(origin).toHaveFocus()
    expect(origin).toHaveAccessibleDescription('Enter an origin')
    expect(screen.getByRole('combobox', { name: 'Destination' })).toHaveAccessibleDescription('Enter a destination')
    expect(screen.getByLabelText('Load weight')).toHaveAccessibleDescription('Enter the load weight')
    expect(callsTo(fetchMock, '/api/trips/analyze/')).toHaveLength(0)
  })

  it('refuses an origin whose text was edited after picking', async () => {
    const fetchMock = backend(() => jsonResponse(200, RESULT))
    const user = userEvent.setup()
    render(<Panel />)
    await fillValidTrip(user)

    await user.type(screen.getByRole('combobox', { name: 'Origin' }), ' x')
    await user.click(screen.getByRole('button', { name: 'Compare routes' }))

    expect(screen.getByRole('combobox', { name: 'Origin' })).toHaveAccessibleDescription(
      expect.stringContaining('Choose the origin from the suggestions'),
    )
    expect(callsTo(fetchMock, '/api/trips/analyze/')).toHaveLength(0)
  })

  it('refuses the same place as origin and destination', async () => {
    backend(() => jsonResponse(200, RESULT))
    const user = userEvent.setup()
    render(<Panel />)
    await pick(user, 'Origin', 'Denv')
    await pick(user, 'Destination', 'Denv')

    await user.click(screen.getByRole('button', { name: 'Compare routes' }))

    expect(screen.getByRole('combobox', { name: 'Destination' })).toHaveAccessibleDescription(
      'Destination must be at least 1 mile from the origin',
    )
  })

  it('re-checks the departure when submitting', async () => {
    const fetchMock = backend(() => jsonResponse(200, RESULT))
    const user = userEvent.setup()
    render(<Panel />)
    await fillValidTrip(user)
    setDeparture('2026-12-07', '12:00')

    vi.setSystemTime(new Date('2026-12-07T19:16:00Z')) // the form stayed open 16 minutes
    await user.click(screen.getByRole('button', { name: 'Compare routes' }))

    expect(screen.getByLabelText('Departure date')).toHaveFocus()
    expect(screen.getByLabelText('Departure date')).toHaveAccessibleDescription(
      expect.stringContaining('Departure time must not be more than 15 minutes in the past'),
    )
    expect(callsTo(fetchMock, '/api/trips/analyze/')).toHaveLength(0)
  })

  it('tells the user when a new origin changes the time zone', async () => {
    backend(() => jsonResponse(200, RESULT))
    const user = userEvent.setup()
    render(<Panel />)
    await pick(user, 'Origin', 'Chic')
    expect(screen.getByText('Times in America/Chicago (CST)')).toBeVisible()

    await user.clear(screen.getByRole('combobox', { name: 'Origin' }))
    await pick(user, 'Origin', 'Phoe')

    expect(
      screen.getByText("The departure time is now read in America/Phoenix (MST), the new origin's time zone. Check it."),
    ).toHaveAttribute('role', 'status')
    expect(screen.getByText('Times in America/Phoenix (MST)')).toBeVisible()
  })

  it('shows server validation errors next to their fields', async () => {
    backend(() =>
      jsonResponse(400, {
        error: {
          code: 'invalid_request',
          message: 'Departure offset does not match origin time zone (America/Denver, -07:00)',
          fields: {
            departure_time: ['Departure offset does not match origin time zone (America/Denver, -07:00)'],
            'destination.lat': ['Choose a place in the United States'],
          },
        },
      }),
    )
    const user = userEvent.setup()
    render(<Panel />)
    await fillValidTrip(user)

    await user.click(screen.getByRole('button', { name: 'Compare routes' }))

    const destination = await screen.findByRole('combobox', { name: 'Destination' })
    await vi.waitFor(() => expect(destination).toHaveAccessibleDescription('Choose a place in the United States'))
    expect(destination).toHaveFocus()
    expect(screen.getByLabelText('Departure time')).toHaveAccessibleDescription(
      expect.stringContaining('Departure offset does not match origin time zone (America/Denver, -07:00)'),
    )
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()

    setDeparture('2026-12-08', '09:00')
    expect(screen.getByLabelText('Departure time')).toHaveAccessibleDescription(
      expect.not.stringContaining('Departure offset'),
    )
    expect(destination).toHaveAccessibleDescription('Choose a place in the United States')
  })

  it.each([
    [503, { error: { code: 'provider_unavailable', message: 'The routing service is unavailable. Try again later.' } }],
    [422, { error: { code: 'no_route', message: 'No truck route exists between these places.' } }],
  ])('shows a %i failure above the button', async (status, body) => {
    backend(() => jsonResponse(status, body))
    const user = userEvent.setup()
    render(<Panel />)
    await fillValidTrip(user)

    await user.click(screen.getByRole('button', { name: 'Compare routes' }))

    expect(await screen.findByRole('alert')).toHaveTextContent(body.error.message)
    expect(screen.getByRole('button', { name: 'Compare routes' })).toBeEnabled()
    expect(screen.queryByRole('region', { name: 'Analysis result' })).not.toBeInTheDocument()
  })
})
