import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { LAYER, SOURCE } from './features/map/overlayLayers'
import { MAP_STYLE_URL } from './lib/config'
import { ANALYSIS } from './test/analysis'
import { jsonResponse, stubFetch } from './test/api'
import { MapLibreMap } from './test/fakeMapLibre'
import { CHICAGO, DENVER } from './test/places'

// jsdom has no WebGL, so MapLibre is replaced by a fake that records how it is used.
vi.mock('maplibre-gl', () => import('./test/fakeMapLibre'))
vi.mock('maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url', () => ({ default: '/worker.js' }))

function healthy() {
  return stubFetch((url) => {
    if (url.pathname === '/api/geocode/') {
      const q = url.searchParams.get('q')!.toLowerCase()
      return jsonResponse(200, { results: [DENVER, CHICAGO].filter((p) => p.label.toLowerCase().startsWith(q)) })
    }
    if (url.pathname === '/api/trips/analyze/') return jsonResponse(200, ANALYSIS)
    return jsonResponse(200, { status: 'ok' })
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

    await user.type(screen.getByRole('combobox', { name: 'Origin' }), 'Denv')
    await screen.findByRole('option')
    await user.keyboard('{ArrowDown}{Enter}')
    await user.type(screen.getByRole('combobox', { name: 'Destination' }), 'Chic')
    await screen.findByRole('option')
    await user.keyboard('{ArrowDown}{Enter}')
    await user.type(screen.getByLabelText('Load weight'), '35000')
    await user.click(screen.getByRole('button', { name: 'Compare routes' }))

    expect(await screen.findByRole('region', { name: 'Map legend' })).toBeVisible()
    // The keyboard way in comes right after the form, before the map's own controls.
    expect(screen.getByRole('button', { name: 'Inspect checkpoints' })).toAppearBefore(screen.getByTestId('map'))
    expect(theMap().callsOf('setData')).toHaveLength(2)
    expect(theMap().callsOf('fitBounds')).toHaveLength(1)
    expect(theMap().getLayer(LAYER.checkpoint)?.filter).toEqual(['==', ['get', 'route_id'], 'route_1'])

    theMap().renderedFeatures = [
      { layer: { id: LAYER.checkpoint }, properties: { checkpoint_id: 'route_1_cp_001', route_id: 'route_1' } },
    ]
    act(() => theMap().emit('click', { point: { x: 1, y: 1 } }))

    expect(screen.getByRole('heading', { name: 'Checkpoint 2 of 4' })).toHaveFocus()
    expect(screen.getByText('Tue, Dec 8, 12:20 PM MST')).toBeVisible() // in the origin's zone, Denver
    expect(theMap().getLayer(LAYER.selectedRing)?.filter).toEqual(['==', ['get', 'checkpoint_id'], 'route_1_cp_001'])
    expect(theMap().callsOf('setData')).toHaveLength(2)
  })

  it('shows the ranked route cards, and a clicked card selects its route on the map', async () => {
    healthy()
    const user = userEvent.setup()
    render(<App />)
    act(() => theMap().emit('style.load'))
    expect(screen.getByText(/Pick an origin and a destination/)).toBeVisible()

    await user.type(screen.getByRole('combobox', { name: 'Origin' }), 'Denv')
    await screen.findByRole('option')
    await user.keyboard('{ArrowDown}{Enter}')
    await user.type(screen.getByRole('combobox', { name: 'Destination' }), 'Chic')
    await screen.findByRole('option')
    await user.keyboard('{ArrowDown}{Enter}')
    await user.type(screen.getByLabelText('Load weight'), '35000')
    await user.click(screen.getByRole('button', { name: 'Compare routes' }))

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
