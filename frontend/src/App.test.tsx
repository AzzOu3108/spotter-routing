import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent, { type UserEvent } from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { heatWeight } from './features/map/corridorHeat'
import { MapView } from './features/map/MapView'
import { HEAT_LAYERS, LAYER, SOURCE } from './features/map/overlayLayers'
import { MAP_STYLE_URL } from './lib/config'
import { ANALYSIS, ROUTE_1 } from './test/analysis'
import { jsonResponse, stubFetch } from './test/api'
import { MapLibreMap } from './test/fakeMapLibre'
import { CHICAGO, DENVER } from './test/places'

// jsdom has no WebGL, so MapLibre is replaced by a fake that records how it is used.
vi.mock('maplibre-gl', () => import('./test/fakeMapLibre'))
vi.mock('maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url', () => ({ default: '/worker.js' }))
// The real map component, wrapped so tests can count how often it renders.
vi.mock('./features/map/MapView', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./features/map/MapView')>()
  return { ...actual, MapView: vi.fn(actual.MapView) }
})

function healthy() {
  return stubFetch((url) => {
    if (url.pathname === '/api/geocode/') {
      const q = url.searchParams.get('q')!.toLowerCase()
      return jsonResponse(200, { results: [DENVER, CHICAGO].filter((p) => p.label.toLowerCase().startsWith(q)) })
    }
    if (url.pathname === '/api/trips/weather-plan/') {
      return jsonResponse(200, { url: 'https://api.open-meteo.com/v1/forecast', requests: [] })
    }
    if (url.pathname === '/api/trips/analyze/') return jsonResponse(200, ANALYSIS)
    return jsonResponse(200, { status: 'ok' })
  })
}

/** Denver to Chicago, 35,000 lb, departing now. */
async function compareRoutes(user: UserEvent) {
  await user.type(screen.getByRole('combobox', { name: 'Origin' }), 'Denv')
  await screen.findByRole('option')
  await user.keyboard('{ArrowDown}{Enter}')
  await user.type(screen.getByRole('combobox', { name: 'Destination' }), 'Chic')
  await screen.findByRole('option')
  await user.keyboard('{ArrowDown}{Enter}')
  await user.type(screen.getByLabelText('Load weight'), '35000')
  await user.click(screen.getByRole('button', { name: 'Compare routes' }))
}

/**
 * A desktop layout (jsdom has none): the map right of the 380 px side panel, the open
 * checkpoint panel at its top-left, the legend and the forecast slider at its bottom.
 */
function layOutDesktop() {
  const boxes: [(element: Element) => boolean, { left: number; top: number; width: number; height: number }][] = [
    [(element) => element.getAttribute('data-testid') === 'map', { left: 380, top: 0, width: 1000, height: 800 }],
    [(element) => element.getAttribute('aria-labelledby') === 'checkpoint-heading', { left: 392, top: 12, width: 320, height: 600 }],
    [(element) => element.getAttribute('aria-label') === 'Map legend', { left: 780, top: 640, width: 200, height: 128 }],
    [(element) => element.querySelector('h2')?.textContent === 'Weather along the corridor', { left: 1032, top: 520, width: 336, height: 248 }],
  ]
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    const box = boxes.find(([matches]) => matches(this))?.[1] ?? { left: 0, top: 0, width: 0, height: 0 }
    const rect = { ...box, x: box.left, y: box.top, right: box.left + box.width, bottom: box.top + box.height }
    return { ...rect, toJSON: () => rect }
  })
}

function theMap(): MapLibreMap {
  const map = MapLibreMap.instances[0]
  if (map === undefined) throw new Error('No map was created')
  return map
}

beforeEach(() => {
  MapLibreMap.reset()
  vi.useFakeTimers({ toFake: ['Date'], shouldAdvanceTime: true })
  vi.setSystemTime(new Date('2026-12-07T19:00:00Z'))
})
afterEach(() => {
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('App', () => {
  it('shows the side panel and a map of the US with the keyless style', async () => {
    healthy()
    render(<App />)

    expect(screen.getByRole('heading', { name: 'Weather-Aware Truck Routing' })).toBeVisible()
    expect(screen.getByRole('form', { name: 'Trip details' })).toBeInTheDocument()
    expect(screen.getByRole('main', { name: 'Map' })).toContainElement(screen.getByTestId('map'))
    expect(theMap().options).toMatchObject({ style: MAP_STYLE_URL, zoom: 3.6 })
    expect(theMap().options.container).toBe(screen.getByTestId('map'))
    expect(await screen.findByText('Server connected')).toBeVisible()
    expect(screen.queryByRole('region', { name: 'Map legend' })).not.toBeInTheDocument()
  })

  it('says when the server cannot be reached', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => {
        throw new TypeError('Failed to fetch')
      }),
    )
    render(<App />)

    expect(await screen.findByText(/Server unreachable/)).toBeVisible()
  })

  it('keeps the page and shows a notice when map tiles fail to load', () => {
    healthy()
    render(<App />)
    act(() => theMap().emit('style.load'))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()

    act(() => theMap().emit('error'))

    expect(screen.getByRole('alert')).toHaveTextContent('Some map tiles could not be loaded')
    expect(theMap().callsOf('setStyle')).toHaveLength(0)
    expect(screen.getByRole('heading', { name: 'Weather-Aware Truck Routing' })).toBeVisible()
  })

  it('draws the trip on a plain background when the base map style cannot load', () => {
    healthy()
    render(<App />)

    act(() => theMap().emit('error')) // before the style loaded
    expect(screen.getByRole('alert')).toHaveTextContent('Routes and checkpoints are shown on a plain background')
    const [[, style]] = theMap().callsOf('setStyle') as [[string, { layers: unknown[] }]]
    expect(style.layers).toHaveLength(1)

    act(() => theMap().emit('style.load')) // the plain style loads
    expect(theMap().getSource(SOURCE.routes)).toBeDefined()
    expect(theMap().getLayer(LAYER.checkpoint)).toBeDefined()
    expect(theMap().getLayer(LAYER.label)).toBeUndefined() // no glyphs without a style
    act(() => theMap().emit('error'))
    expect(screen.getByRole('alert')).toHaveTextContent('plain background')
  })

  it('explains when the browser cannot draw the map', async () => {
    healthy()
    MapLibreMap.failConstruction = true
    render(<App />)

    expect(await screen.findByRole('alert')).toHaveTextContent('WebGL is not available')
  })

  it('removes the map when the page unmounts', async () => {
    healthy()
    const { unmount } = render(<App />)
    await waitFor(() => expect(MapLibreMap.instances).toHaveLength(1))

    unmount()

    expect(theMap().removed).toBe(true)
  })

  it('puts an analysis on the map and opens a clicked checkpoint', async () => {
    healthy()
    const user = userEvent.setup()
    render(<App />)
    act(() => theMap().emit('style.load'))

    await compareRoutes(user)

    expect(await screen.findByRole('region', { name: 'Map legend' })).toBeVisible()
    // The keyboard way in comes right after the form, before the map's own controls.
    expect(screen.getByRole('button', { name: 'Inspect checkpoints' })).toAppearBefore(screen.getByTestId('map'))
    expect(theMap().callsOf('setData')).toHaveLength(3)
    expect(theMap().callsOf('fitBounds')).toHaveLength(1)
    expect(theMap().getLayer(LAYER.checkpoint)?.filter).toEqual(['==', ['get', 'route_id'], 'route_1'])

    theMap().renderedFeatures = [
      { layer: { id: LAYER.checkpoint }, properties: { checkpoint_id: 'route_1_cp_001', route_id: 'route_1' } },
    ]
    act(() => theMap().emit('click', { point: { x: 1, y: 1 } }))

    expect(screen.getByRole('heading', { name: 'Checkpoint 2 of 4' })).toHaveFocus()
    expect(screen.getByText('Tue, Dec 8, 12:20 PM MST')).toBeVisible() // in the origin's zone, Denver
    expect(theMap().getLayer(LAYER.selectedRing)?.filter).toEqual(['==', ['get', 'checkpoint_id'], 'route_1_cp_001'])
    expect(theMap().callsOf('setData')).toHaveLength(3)
  })

  it('keeps the checkpoint the user steps to out from under the panels over the map', async () => {
    healthy()
    layOutDesktop()
    const user = userEvent.setup()
    render(<App />)
    act(() => theMap().emit('style.load'))
    await compareRoutes(user)
    // In map pixels: the start under the checkpoint panel, the next under the legend only,
    // the third in the open.
    const onScreen = [
      { x: 100, y: 300 },
      { x: 500, y: 700 },
      { x: 700, y: 300 },
    ]
    theMap().screenPosition = ([longitude]) => {
      const index = ROUTE_1.checkpoints.findIndex((checkpoint) => checkpoint.longitude === longitude)
      return onScreen[index] ?? { x: -1000, y: -1000 }
    }
    const moves = () => theMap().callsOf('easeTo')

    await user.click(screen.getByRole('button', { name: 'Inspect checkpoints' }))
    // Beside the checkpoint panel and above the slider: the middle of 356..976 x 24..496.
    expect(moves()).toEqual([
      ['easeTo', { center: [ROUTE_1.checkpoints[0]!.longitude, ROUTE_1.checkpoints[0]!.latitude], offset: [166, -140], animate: true }],
    ])

    await user.click(screen.getByRole('button', { name: 'Next →' }))
    expect(moves()).toHaveLength(2)

    await user.click(screen.getByRole('button', { name: 'Next →' }))
    expect(moves()).toHaveLength(2)
  })

  it('on a phone, moves the legend and the slider aside while the checkpoint sheet is open', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false }))
    healthy()
    const user = userEvent.setup()
    render(<App />)
    act(() => theMap().emit('style.load'))
    await compareRoutes(user)
    const slider = await screen.findByRole('slider', { name: /Hours after departure/ })
    fireEvent.change(slider, { target: { value: '12' } })
    expect(screen.getByRole('button', { name: 'Legend' })).toBeVisible()

    await user.click(screen.getByRole('button', { name: 'Inspect checkpoints' }))
    expect(screen.getByRole('heading', { name: /Checkpoint 1 of/ })).toBeVisible()
    // Hidden, not removed: the keyboard cannot reach them under the sheet.
    expect(slider).not.toBeVisible()
    expect(screen.getByRole('button', { name: 'Legend', hidden: true })).not.toBeVisible()
    await user.tab()
    await user.tab()
    await user.tab()
    expect(document.activeElement).not.toBe(slider)

    await user.keyboard('{Escape}')
    expect(slider).toBeVisible()
    expect(slider).toHaveValue('12')
    expect(screen.getByRole('button', { name: 'Legend' })).toBeVisible()
  })

  it('keeps the legend and the slider beside an open checkpoint on a wide screen', async () => {
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: query === '(min-width: 768px)' }))
    healthy()
    const user = userEvent.setup()
    render(<App />)
    act(() => theMap().emit('style.load'))
    await compareRoutes(user)

    await user.click(await screen.findByRole('button', { name: 'Inspect checkpoints' }))
    expect(screen.getByRole('slider', { name: /Hours after departure/ })).toBeVisible()
    expect(screen.getByRole('region', { name: 'Map legend' })).toBeVisible()
  })

  it('moves the forecast through 49 hours without re-rendering the map or calling the server', async () => {
    const fetchMock = healthy()
    const user = userEvent.setup()
    render(<App />)
    act(() => theMap().emit('style.load'))
    await compareRoutes(user)
    const slider = await screen.findByRole('slider', { name: /Hours after departure/ })
    // The keyboard reaches the slider before the map's own controls.
    expect(slider).toAppearBefore(screen.getByTestId('map'))

    const mapRenders = vi.mocked(MapView).mock.calls.length
    const requests = fetchMock.mock.calls.length
    const setData = theMap().callsOf('setData').length
    for (let hour = 1; hour <= 48; hour++) {
      fireEvent.change(slider, { target: { value: String(hour) } })
      await act(() => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())))
    }

    expect(vi.mocked(MapView).mock.calls).toHaveLength(mapRenders)
    expect(fetchMock.mock.calls).toHaveLength(requests)
    expect(theMap().callsOf('setData')).toHaveLength(setData)
    for (const { id, score } of HEAT_LAYERS) {
      expect(theMap().getLayer(id)?.paint['heatmap-weight']).toEqual(heatWeight(48, score))
    }
    expect(slider).toHaveAttribute('aria-valuetext', '+48 h · Thu, Dec 10, 8:00 AM MST')
    expect(screen.getByText('No forecast available at this hour.')).toBeVisible()
    expect(screen.getByText('No forecast available at +48 h')).toBeVisible() // over the map
  })

  it('starts a new analysis at departure', async () => {
    healthy()
    const user = userEvent.setup()
    render(<App />)
    act(() => theMap().emit('style.load'))
    await compareRoutes(user)
    fireEvent.change(await screen.findByRole('slider', { name: /Hours after departure/ }), { target: { value: '20' } })

    await user.click(screen.getByRole('button', { name: 'Compare routes' }))
    await waitFor(() =>
      expect(screen.getByRole('slider', { name: /Hours after departure/ })).toHaveAttribute(
        'aria-valuetext',
        '+0 h · Tue, Dec 8, 8:00 AM MST',
      ),
    )
  })

  it('shows the ranked route cards, and a clicked card selects its route on the map', async () => {
    healthy()
    const user = userEvent.setup()
    render(<App />)
    act(() => theMap().emit('style.load'))
    expect(screen.getByText(/Pick an origin and a destination/)).toBeVisible()

    await compareRoutes(user)

    expect(await screen.findByRole('region', { name: 'Recommended: Route 1' })).toBeVisible()
    expect(screen.queryByText(/Pick an origin and a destination/)).not.toBeInTheDocument()
    const routeCard = (label: string) => screen.getByRole('button', { name: label })
    expect(routeCard('Route 1')).toHaveAttribute('aria-pressed', 'true')

    const setDataBefore = theMap().callsOf('setData').length
    await user.click(routeCard('Route 2'))

    expect(routeCard('Route 2')).toHaveAttribute('aria-pressed', 'true')
    expect(routeCard('Route 1')).toHaveAttribute('aria-pressed', 'false')
    expect(theMap().getLayer(LAYER.checkpoint)?.filter).toEqual(['==', ['get', 'route_id'], 'route_2'])
    expect(theMap().callsOf('setData')).toHaveLength(setDataBefore) // restyled, no new data
  })
})
