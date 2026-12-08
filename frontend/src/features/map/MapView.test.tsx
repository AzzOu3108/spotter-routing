import { act, render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ANALYSIS, CHICAGO, DENVER, ROUTE_1, ROUTE_2, withRoutes } from '../../test/analysis'
import { MapLibreMap, Marker, Popup } from '../../test/fakeMapLibre'
import type { AnalyzeTripResponse } from '../../types/api'
import { FORECAST_HOURS, createForecastHour } from '../forecast/forecastHour'
import { heatWeight } from './corridorHeat'
import { MapView, type MapViewProps } from './MapView'
import { HEAT_LAYERS, LABEL_MIN_ZOOM, LAYER, SOURCE } from './overlayLayers'
import { RISK_STYLES, ROUTE_COLORS } from './risk'

vi.mock('maplibre-gl', () => import('../../test/fakeMapLibre'))
vi.mock('maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url', () => ({ default: '/worker.js' }))

function props(overrides: Partial<MapViewProps> = {}): MapViewProps {
  return {
    result: ANALYSIS,
    selectedRouteId: 'route_1',
    selectedCheckpointId: null,
    forecastHour: createForecastHour(),
    onSelectRoute: vi.fn(),
    onSelectCheckpoint: vi.fn(),
    ...overrides,
  }
}

function setup(overrides: Partial<MapViewProps> = {}) {
  const initial = props(overrides)
  const view = render(<MapView {...initial} />)
  const map = MapLibreMap.instances[0]!
  act(() => map.emit('style.load'))
  const rerender = (next: Partial<MapViewProps>) => view.rerender(<MapView {...initial} {...next} />)
  return { map, rerender, unmount: view.unmount, props: initial }
}

function features(map: MapLibreMap, source: string) {
  const data = map.sources.get(source)?.data as { features: Array<{ properties: Record<string, unknown> }> } | undefined
  if (data === undefined) throw new Error(`Source ${source} does not exist`)
  return data.features
}

/** Let the browser draw a frame (and run what waited for it). */
async function nextFrame() {
  await act(() => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())))
}

const HEAT_IDS = HEAT_LAYERS.map(({ id }) => id)

/** The heatmap weight changes among some calls. */
function weightChanges(calls: unknown[][]) {
  return calls.filter(
    ([method, layer, name]) => method === 'setPaintProperty' && HEAT_IDS.includes(layer as string) && name === 'heatmap-weight',
  )
}

/** Each band's weight on the map, Low to No Travel. */
function heatWeights(map: MapLibreMap) {
  return HEAT_IDS.map((id) => map.getLayer(id)?.paint['heatmap-weight'])
}

/** The bands' weights for an hour. */
function weightsAt(hour: number) {
  return HEAT_LAYERS.map(({ score }) => heatWeight(hour, score))
}

function trucks(map: MapLibreMap) {
  return Marker.instances.map((marker) => ({
    on: map.markers.has(marker),
    at: marker.lngLat,
    text: marker.element.textContent,
  }))
}

/** The calls made from now on. */
function callsAfter(map: MapLibreMap) {
  const start = map.calls.length
  return () => map.calls.slice(start)
}

beforeEach(() => MapLibreMap.reset())

describe('MapView', () => {
  it('draws every route and checkpoint once and fits all routes', () => {
    const { map } = setup()

    expect(map.callsOf('setData')).toHaveLength(3) // corridor, routes, checkpoints
    expect(features(map, SOURCE.routes).map((f) => f.properties.route_id)).toEqual(['route_1', 'route_2', 'route_3'])
    expect(features(map, SOURCE.checkpoints)).toHaveLength(9)
    expect(map.callsOf('fitBounds')).toEqual([
      [
        'fitBounds',
        [
          [-104.9903, 38.6],
          [-87.6298, 44.9],
        ],
        { padding: 56, maxZoom: 10 },
      ],
    ])
  })

  it('starts with the selected route emphasised and only its checkpoints shown', () => {
    const { map } = setup()
    const selected = ['==', ['get', 'route_id'], 'route_1']

    expect(map.getLayer(LAYER.routeLine)?.paint['line-width']).toEqual(['case', selected, 6, 3])
    expect(map.getLayer(LAYER.routeLine)?.paint['line-opacity']).toEqual(['case', selected, 1, 0.45])
    expect(map.getLayer(LAYER.routeLine)?.layout['line-sort-key']).toEqual(['case', selected, 1, 0])
    expect(map.getLayer(LAYER.checkpoint)?.filter).toEqual(selected)
    expect(map.getLayer(LAYER.label)?.filter).toEqual(selected)
    expect(map.getLayer(LAYER.noTravelRing)?.filter).toEqual(['all', selected, ['==', ['get', 'risk'], 'No Travel']])
    expect(map.getLayer(LAYER.selectedRing)?.filter).toEqual(['==', ['get', 'checkpoint_id'], ''])
  })

  it('changes the selection by restyling only: no new data, no refit, same map', () => {
    const { map, rerender } = setup()
    const after = callsAfter(map)

    rerender({ selectedRouteId: 'route_2', selectedCheckpointId: 'route_2_cp_001' })

    const calls = after()
    expect(calls.map(([method]) => method)).not.toContain('setData')
    expect(calls.map(([method]) => method)).not.toContain('fitBounds')
    expect(new Set(calls.map(([method]) => method))).toEqual(
      new Set(['setPaintProperty', 'setLayoutProperty', 'setFilter']),
    )
    expect(map.getLayer(LAYER.checkpoint)?.filter).toEqual(['==', ['get', 'route_id'], 'route_2'])
    expect(map.getLayer(LAYER.selectedRing)?.filter).toEqual(['==', ['get', 'checkpoint_id'], 'route_2_cp_001'])
    expect(MapLibreMap.instances).toHaveLength(1)
  })

  it('keeps the map and its data when the page re-renders', () => {
    const { map, rerender } = setup()
    const after = callsAfter(map)

    rerender({ onSelectRoute: vi.fn(), onSelectCheckpoint: vi.fn() })

    expect(after()).toEqual([])
    expect(MapLibreMap.instances).toHaveLength(1)
  })

  it('replaces the data and fits again for a new analysis, and clears it without one', () => {
    const { map, rerender } = setup()

    rerender({ result: withRoutes(2) })
    expect(map.callsOf('setData')).toHaveLength(6)
    expect(features(map, SOURCE.routes)).toHaveLength(2)
    expect(map.callsOf('fitBounds')).toHaveLength(2)

    rerender({ result: null, selectedRouteId: null })
    expect(features(map, SOURCE.routes)).toEqual([])
    expect(features(map, SOURCE.checkpoints)).toEqual([])
    expect(features(map, SOURCE.corridor)).toEqual([])
    expect(map.callsOf('fitBounds')).toHaveLength(2)
  })

  it.each([1, 2] as const)('copes with %i route(s)', (count) => {
    const { map } = setup({ result: withRoutes(count) })

    expect(features(map, SOURCE.routes)).toHaveLength(count)
    expect(map.getLayer(LAYER.checkpoint)?.filter).toEqual(['==', ['get', 'route_id'], 'route_1'])
  })

  it('waits for the style before drawing', () => {
    render(<MapView {...props()} />)
    const map = MapLibreMap.instances[0]!

    expect(map.calls).toEqual([])
    act(() => map.emit('style.load'))
    expect(map.callsOf('setData')).toHaveLength(3)
  })

  it('draws the analysis again on the plain style when the base map fails', () => {
    render(<MapView {...props()} />)
    const map = MapLibreMap.instances[0]!

    act(() => map.emit('error'))
    act(() => map.emit('style.load'))

    expect(map.callsOf('setStyle')).toEqual([['setStyle', expect.anything(), { diff: false }]])
    expect(features(map, SOURCE.routes)).toHaveLength(3)
    expect(map.getLayer(LAYER.checkpoint)?.filter).toEqual(['==', ['get', 'route_id'], 'route_1'])
    expect(map.getLayer(LAYER.label)).toBeUndefined()
  })

  it('redraws the overlay on a new style, without moving the map', () => {
    const { map, rerender } = setup()
    rerender({ selectedRouteId: 'route_2' })

    act(() => map.setStyle({ version: 8, sources: {}, layers: [] })) // drops sources and layers
    act(() => map.emit('style.load'))

    expect(features(map, SOURCE.routes)).toHaveLength(3)
    expect(features(map, SOURCE.checkpoints)).toHaveLength(9)
    expect(map.getLayer(LAYER.checkpoint)?.filter).toEqual(['==', ['get', 'route_id'], 'route_2'])
    expect(map.callsOf('fitBounds')).toHaveLength(1) // the user's view is kept
  })

  it('rings No Travel checkpoints in the No Travel colour', () => {
    const { map } = setup()

    expect(map.getLayer(LAYER.noTravelRing)?.paint['circle-stroke-color']).toBe(RISK_STYLES['No Travel'].color)
  })

  it('hides checkpoint numbers at low zoom', () => {
    const { map } = setup()

    expect(map.getLayer(LAYER.label)?.minzoom).toBe(LABEL_MIN_ZOOM)
    expect(LABEL_MIN_ZOOM).toBeGreaterThan(3.6) // the starting US view shows no numbers
  })

  describe('clicks', () => {
    it('selects a clicked route line', () => {
      const { map, props: given } = setup()
      map.renderedFeatures = [{ layer: { id: LAYER.routeHit }, properties: { route_id: 'route_2' } }]

      act(() => map.emit('click', { point: { x: 5, y: 5 } }))

      expect(given.onSelectRoute).toHaveBeenCalledWith('route_2')
      expect(given.onSelectCheckpoint).not.toHaveBeenCalled()
    })

    it('opens a clicked checkpoint, even on top of a route line', () => {
      const { map, props: given } = setup()
      map.renderedFeatures = [
        { layer: { id: LAYER.checkpoint }, properties: { checkpoint_id: 'route_1_cp_002', route_id: 'route_1' } },
        { layer: { id: LAYER.routeHit }, properties: { route_id: 'route_3' } },
      ]

      act(() => map.emit('click', { point: { x: 5, y: 5 } }))

      expect(given.onSelectCheckpoint).toHaveBeenCalledWith('route_1_cp_002')
      expect(given.onSelectRoute).not.toHaveBeenCalled()
    })

    it('ignores clicks on empty map, and before the overlay exists', () => {
      const given = props()
      render(<MapView {...given} />)
      const map = MapLibreMap.instances[0]!
      map.renderedFeatures = [{ layer: { id: LAYER.routeHit }, properties: { route_id: 'route_2' } }]
      act(() => map.emit('click', { point: { x: 5, y: 5 } })) // style not loaded: no layers yet
      act(() => map.emit('style.load'))
      map.renderedFeatures = []
      act(() => map.emit('click', { point: { x: 5, y: 5 } }))

      expect(given.onSelectRoute).not.toHaveBeenCalled()
      expect(given.onSelectCheckpoint).not.toHaveBeenCalled()
    })

    it('calls the newest callbacks after a re-render', () => {
      const { map, rerender } = setup()
      const onSelectRoute = vi.fn()
      rerender({ onSelectRoute })
      map.renderedFeatures = [{ layer: { id: LAYER.routeHit }, properties: { route_id: 'route_3' } }]

      act(() => map.emit('click', { point: { x: 5, y: 5 } }))

      expect(onSelectRoute).toHaveBeenCalledWith('route_3')
    })
  })

  describe('hover text', () => {
    it.each([
      ['No Travel', '3', 'Checkpoint 3: No Travel risk'],
      ['Unknown', '4', 'Checkpoint 4: No forecast'],
      ['High', '2', 'Checkpoint 2: High risk'],
    ])('names a %s checkpoint in words', (risk, label, text) => {
      const { map } = setup()
      map.renderedFeatures = [{ layer: { id: LAYER.checkpoint }, properties: { risk, label } }]

      act(() => map.emit('mousemove', { point: { x: 1, y: 1 }, lngLat: { lng: 0, lat: 0 } }))

      const popup = Popup.instances[0]!
      expect(popup.text).toBe(text)
      expect(popup.open).toBe(true)
      expect(map.getCanvas().style.cursor).toBe('pointer')
    })

    it('names a route, and closes when the pointer leaves', () => {
      const { map } = setup()
      map.renderedFeatures = [{ layer: { id: LAYER.routeHit }, properties: { route_id: 'route_2', label: 'Route 2' } }]
      act(() => map.emit('mousemove', { point: { x: 1, y: 1 }, lngLat: { lng: 0, lat: 0 } }))
      expect(Popup.instances[0]!.text).toBe('Route 2')

      map.renderedFeatures = []
      act(() => map.emit('mousemove', { point: { x: 1, y: 1 }, lngLat: { lng: 0, lat: 0 } }))
      expect(Popup.instances[0]!.open).toBe(false)
      expect(map.getCanvas().style.cursor).toBe('')

      map.renderedFeatures = [{ layer: { id: LAYER.routeHit }, properties: { label: 'Route 2' } }]
      act(() => map.emit('mousemove', { point: { x: 1, y: 1 }, lngLat: { lng: 0, lat: 0 } }))
      map.getCanvas().dispatchEvent(new MouseEvent('mouseleave'))
      expect(Popup.instances[0]!.open).toBe(false)
    })
  })

  describe('corridor heatmap', () => {
    it('draws the corridor under the place names and every trip layer, at departure', () => {
      const { map } = setup()

      expect(map.layerOrder()).toEqual([
        'base-land',
        'trip-corridor-heat-0', // Low, at the bottom
        'trip-corridor-heat-1',
        'trip-corridor-heat-2',
        'trip-corridor-heat-3',
        'trip-corridor-heat-4', // No Travel, on top of the bands
        'base-place-names',
        LAYER.routeHit,
        LAYER.routeLine,
        LAYER.noTravelRing,
        LAYER.checkpoint,
        LAYER.selectedRing,
        LAYER.label,
      ])
      expect(features(map, SOURCE.corridor)).toHaveLength(4)
      expect(heatWeights(map)).toEqual(weightsAt(0))
      for (const id of HEAT_IDS) {
        const paint = map.getLayer(id)!.paint
        expect(paint['heatmap-radius']).toEqual(expect.arrayContaining(['interpolate', ['exponential', 2]]))
        expect(paint['heatmap-opacity']).toEqual(expect.arrayContaining(['interpolate', ['linear']]))
      }
    })

    it('keeps the heatmap lowest on the plain style, which has no place names', () => {
      render(<MapView {...props()} />)
      const map = MapLibreMap.instances[0]!
      act(() => map.emit('error'))
      act(() => map.emit('style.load'))

      expect(map.layerOrder().slice(0, 6)).toEqual(['background', ...HEAT_IDS])
    })

    it('follows the slider through all 49 hours with paint changes only: no data, no refit', async () => {
      const { map, props: initial } = setup()
      const after = callsAfter(map)

      for (let hour = 1; hour <= FORECAST_HOURS; hour++) {
        act(() => initial.forecastHour.set(hour))
        await nextFrame()
        expect(heatWeights(map)).toEqual(weightsAt(hour))
      }
      act(() => initial.forecastHour.set(0))
      await nextFrame()

      expect(weightChanges(after())).toHaveLength((FORECAST_HOURS + 1) * HEAT_IDS.length)
      expect(after().filter(([method]) => method !== 'setPaintProperty')).toEqual([])
      expect(heatWeights(map)).toEqual(weightsAt(0))
    })

    it('restyles once per frame however fast the slider moves', async () => {
      const { map, props: initial } = setup()
      const after = callsAfter(map)

      act(() => {
        for (let hour = 1; hour <= 30; hour++) initial.forecastHour.set(hour)
      })
      expect(weightChanges(after())).toEqual([]) // nothing before the frame
      await nextFrame()

      expect(weightChanges(after())).toEqual(
        HEAT_LAYERS.map(({ id, score }) => ['setPaintProperty', id, 'heatmap-weight', heatWeight(30, score)]),
      )
    })

    it('shows the same hour again on a new style', async () => {
      const { map, props: initial } = setup()
      act(() => initial.forecastHour.set(12))
      await nextFrame()

      act(() => map.setStyle({ version: 8, sources: {}, layers: [] }))
      act(() => map.emit('style.load'))

      expect(heatWeights(map)).toEqual(weightsAt(12))
      expect(features(map, SOURCE.corridor)).toHaveLength(4)
    })

    it('follows a new slider (a new analysis) and lets go of the old one', async () => {
      const { map, props: initial, rerender } = setup()
      const next = createForecastHour()
      rerender({ result: withRoutes(2), forecastHour: next })
      const after = callsAfter(map)

      act(() => initial.forecastHour.set(5))
      await nextFrame()
      expect(weightChanges(after())).toEqual([])

      act(() => next.set(7))
      await nextFrame()
      expect(heatWeights(map)).toEqual(weightsAt(7))
    })

    it('cancels a pending restyle when it unmounts', async () => {
      const { map, props: initial, unmount } = setup()
      const after = callsAfter(map)

      act(() => initial.forecastHour.set(3)) // a frame is now pending
      unmount()
      await nextFrame()

      expect(weightChanges(after())).toEqual([])
    })
  })

  describe('truck markers', () => {
    it('puts one truck per route at its start at departure', () => {
      const { map } = setup()

      expect(trucks(map)).toEqual([
        { on: true, at: DENVER, text: 'Route 1' },
        { on: true, at: DENVER, text: 'Route 2' },
        { on: true, at: DENVER, text: 'Route 3' },
      ])
      expect(Marker.instances[0]!.element).toHaveAttribute('aria-hidden', 'true')
    })

    it("moves each truck to the backend's position for the hour, and shows when it has arrived", async () => {
      const { map, props: initial } = setup()

      act(() => initial.forecastHour.set(7))
      await nextFrame()
      expect(trucks(map)[0]).toEqual({ on: true, at: ROUTE_1.positions_by_hour[7]!.coordinates, text: 'Route 1' })
      expect(trucks(map)[1]).toEqual({ on: true, at: ROUTE_2.positions_by_hour[7]!.coordinates, text: 'Route 2' })

      // Route 1 takes 51,000 s (14.2 h): arrived at +15 h, while the heatmap goes on.
      act(() => initial.forecastHour.set(15))
      await nextFrame()
      expect(trucks(map)[0]).toEqual({ on: true, at: CHICAGO, text: 'Route 1 · arrived' })

      act(() => initial.forecastHour.set(14))
      await nextFrame()
      expect(trucks(map)[0]?.text).toBe('Route 1')
    })

    it('moves the same trucks without changing the map data or style', async () => {
      const { map, props: initial } = setup()
      const after = callsAfter(map)

      for (let hour = 1; hour <= FORECAST_HOURS; hour++) {
        act(() => initial.forecastHour.set(hour))
        await nextFrame()
      }

      expect(Marker.instances[0]!.moves).toHaveLength(FORECAST_HOURS + 1)
      expect(Marker.instances).toHaveLength(3)
      expect(after().filter(([method]) => method !== 'setPaintProperty')).toEqual([])
    })

    it('keeps the trucks through a style reload', () => {
      const { map } = setup()

      act(() => map.setStyle({ version: 8, sources: {}, layers: [] }))
      act(() => map.emit('style.load'))

      expect(trucks(map).every((truck) => truck.on)).toBe(true)
      expect(Marker.instances).toHaveLength(3)
    })

    it('replaces the trucks for a new analysis and removes them without one', () => {
      const { map, rerender } = setup()

      rerender({ result: withRoutes(1), forecastHour: createForecastHour() })
      expect(map.markers.size).toBe(1)
      expect(Marker.instances).toHaveLength(4)

      rerender({ result: null, selectedRouteId: null })
      expect(map.markers.size).toBe(0)
    })

    it('waits for a position before placing a truck, and still places the others', () => {
      const { map } = setup({ result: { ...ANALYSIS, routes: [{ ...ROUTE_1, positions_by_hour: [] }, ROUTE_2] } })

      expect(trucks(map)).toEqual([
        { on: false, at: null, text: '' },
        { on: true, at: DENVER, text: 'Route 2' },
      ])
    })

    it('adds each truck to the map once and only moves it after that', async () => {
      const { props: initial } = setup()

      for (let hour = 1; hour <= FORECAST_HOURS; hour++) {
        act(() => initial.forecastHour.set(hour))
        await nextFrame()
      }

      expect(Marker.instances.map((marker) => marker.addCount)).toEqual([1, 1, 1])
    })

    it("draws each truck in its route's colour, centred on its position", () => {
      setup()

      Marker.instances.forEach((marker, index) => {
        expect(marker.element.firstElementChild).toHaveStyle({ backgroundColor: ROUTE_COLORS[index] })
        expect(marker.options).toMatchObject({ anchor: 'top', offset: [0, -14] })
      })
    })

    it('places new trucks at the hour the slider is already at', () => {
      const { map, rerender } = setup()
      const later = createForecastHour()
      later.set(7)

      rerender({ result: withRoutes(1), forecastHour: later })

      expect(trucks(map).filter((truck) => truck.on)).toEqual([
        { on: true, at: ROUTE_1.positions_by_hour[7]!.coordinates, text: 'Route 1' },
      ])
    })

    it('follows a new slider for the same analysis, and lets go of the old one', async () => {
      const { map, props: initial, rerender } = setup()
      const next = createForecastHour()
      rerender({ forecastHour: next })
      const placed = () => trucks(map).filter((truck) => truck.on)

      act(() => initial.forecastHour.set(15))
      await nextFrame()
      expect(placed().map((truck) => truck.text)).toEqual(['Route 1', 'Route 2', 'Route 3'])

      act(() => next.set(15))
      await nextFrame()
      expect(placed().map((truck) => truck.text)).toEqual([
        'Route 1 · arrived',
        'Route 2 · arrived',
        'Route 3 · arrived',
      ])
    })

    it('stops moving the trucks when it unmounts', async () => {
      const { props: initial, unmount } = setup()
      unmount()
      const moves = Marker.instances.map((marker) => marker.moves.length)

      act(() => initial.forecastHour.set(5))
      await nextFrame()

      expect(Marker.instances.map((marker) => marker.moves.length)).toEqual(moves)
    })
  })

  it('removes the map on unmount', () => {
    const view = render(<MapView {...props({ result: null as AnalyzeTripResponse | null })} />)

    view.unmount()

    expect(MapLibreMap.instances[0]!.removed).toBe(true)
  })
})
