import { act, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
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

/** How each truck is stacked: its tag as shown (null when hidden), its z-index and its offset. */
function stacking() {
  return Marker.instances.map((marker) => {
    const tag = marker.element.lastElementChild as HTMLElement
    return { tag: tag.hidden ? null : tag.textContent, z: marker.element.style.zIndex, offset: marker.options.offset }
  })
}

/** A plain projection at `pxPerDegree`, like the fake map's own but at another zoom. */
function zoomTo(map: MapLibreMap, pxPerDegree: number) {
  map.screenPosition = ([longitude, latitude]) => ({ x: (longitude + 180) * pxPerDegree, y: (90 - latitude) * pxPerDegree })
  act(() => map.emit('zoom'))
}

/** A truck on its own: the badge centred on its position. */
const ALONE = [0, -14]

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

  it('credits Open-Meteo in the attribution control, in full on wide maps', () => {
    render(<MapView {...props()} />)
    const control = MapLibreMap.instances[0]!.options.attributionControl as Record<string, unknown>

    // Unset, MapLibre adds the ⓘ button that folds the credits only on maps 640 px wide or less.
    expect(control).not.toHaveProperty('compact')
    const credit = document.createElement('div')
    credit.innerHTML = String(control.customAttribution)
    const link = credit.querySelector('a')!
    expect(credit.textContent).toBe('Weather data by Open-Meteo.com')
    expect(link.getAttribute('href')).toBe('https://open-meteo.com/')
    expect(link.getAttribute('rel')).toBe('noopener')
  })

  it('keeps the same map, and so its credits, when the base map fails', () => {
    render(<MapView {...props()} />)
    const map = MapLibreMap.instances[0]!
    const control = map.options.attributionControl

    act(() => map.emit('error'))
    act(() => map.emit('style.load'))

    // The credit belongs to the control, not the style: swapping the style keeps it.
    expect(MapLibreMap.instances).toEqual([map])
    expect(map.removed).toBe(false)
    expect(map.options.attributionControl).toBe(control)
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
    it('puts one truck per route at its start at departure, stacked with the recommended one on top', () => {
      const { map } = setup()

      expect(trucks(map).map(({ on, at }) => ({ on, at }))).toEqual([
        { on: true, at: DENVER },
        { on: true, at: DENVER },
        { on: true, at: DENVER },
      ])
      // The top truck says how many the stack holds; the others peek out up and to the right.
      expect(stacking()).toEqual([
        { tag: 'Route 1 · +2 more', z: '3', offset: ALONE },
        { tag: null, z: '2', offset: [6, -20] },
        { tag: null, z: '1', offset: [12, -26] },
      ])
      expect(Marker.instances[0]!.element).toHaveAttribute('aria-hidden', 'true')
    })

    it("puts the selected route's truck on top, and keeps it there wherever trucks overlap", async () => {
      const { rerender, props: initial } = setup()

      rerender({ selectedRouteId: 'route_3' })
      expect(stacking()).toEqual([
        { tag: null, z: '2', offset: [6, -20] },
        { tag: null, z: '1', offset: [12, -26] },
        { tag: 'Route 3 · +2 more', z: '3', offset: ALONE },
      ])

      // Apart, each truck has its own tag, and the selected one is still drawn above the rest.
      act(() => initial.forecastHour.set(7))
      await nextFrame()
      expect(stacking()).toEqual([
        { tag: 'Route 1', z: '2', offset: ALONE },
        { tag: 'Route 2', z: '1', offset: ALONE },
        { tag: 'Route 3', z: '3', offset: ALONE },
      ])

      // Arrived together at the destination.
      act(() => initial.forecastHour.set(15))
      await nextFrame()
      expect(stacking()[2]).toEqual({ tag: 'Route 3 · arrived · +2 more', z: '3', offset: ALONE })

      rerender({ selectedRouteId: null })
      expect(stacking().map(({ tag }) => tag)).toEqual(['Route 1 · arrived · +2 more', null, null])
    })

    it('starts new trucks with the selected route on top', () => {
      setup({ selectedRouteId: 'route_2' })

      expect(stacking()[1]).toEqual({ tag: 'Route 2 · +2 more', z: '3', offset: ALONE })
    })

    it('keeps the selected route on top when its trucks are made again for a new slider', () => {
      const { rerender } = setup()
      rerender({ selectedRouteId: 'route_3' })

      // Same selection, new trucks: nothing re-selects, so they must start with it.
      rerender({ selectedRouteId: 'route_3', forecastHour: createForecastHour() })

      expect(stacking().slice(-3).map(({ tag, z }) => ({ tag, z }))).toEqual([
        { tag: null, z: '2' },
        { tag: null, z: '1' },
        { tag: 'Route 3 · +2 more', z: '3' },
      ])
    })

    it('re-stacks when the zoom changes, keeping apart only the trucks that no longer overlap', async () => {
      const { map, props: initial } = setup()
      act(() => initial.forecastHour.set(14)) // all three near Chicago
      await nextFrame()
      expect(stacking().map(({ tag }) => tag)).toEqual(['Route 1 · +2 more', null, null])

      // Closer in: Routes 1 and 2 still overlap (17 px apart), Route 3 is 42 px away.
      zoomTo(map, 60)
      expect(stacking()).toEqual([
        { tag: 'Route 1 · +1 more', z: '3', offset: ALONE },
        { tag: null, z: '2', offset: [6, -20] },
        { tag: 'Route 3', z: '1', offset: ALONE },
      ])

      zoomTo(map, 1000)
      expect(stacking().map(({ tag, offset }) => ({ tag, offset }))).toEqual([
        { tag: 'Route 1', offset: ALONE },
        { tag: 'Route 2', offset: ALONE },
        { tag: 'Route 3', offset: ALONE },
      ])
    })

    it('touches a truck only when its stacking changes', async () => {
      const { map, props: initial } = setup()
      zoomTo(map, 1000) // close in: apart from +1 h to +13 h
      act(() => initial.forecastHour.set(5))
      await nextFrame()
      const setOffset = vi.spyOn(Marker.prototype, 'setOffset')

      for (let hour = 6; hour <= 13; hour++) {
        act(() => initial.forecastHour.set(hour))
        await nextFrame()
      }

      expect(setOffset).not.toHaveBeenCalled()
      setOffset.mockRestore()
    })

    it('stops listening to the zoom when its trucks are replaced', () => {
      const { map, rerender } = setup()
      expect(map.handlers.zoom).toHaveLength(1)

      rerender({ result: withRoutes(2) })
      expect(map.handlers.zoom).toHaveLength(1)
      rerender({ result: null, selectedRouteId: null })
      expect(map.handlers.zoom).toEqual([])
    })

    it("moves each truck to the backend's position for the hour, and shows when it has arrived", async () => {
      const { map, props: initial } = setup()

      act(() => initial.forecastHour.set(7))
      await nextFrame()
      expect(trucks(map)[0]).toEqual({ on: true, at: ROUTE_1.positions_by_hour[7]!.coordinates, text: 'Route 1' })
      expect(trucks(map)[1]).toEqual({ on: true, at: ROUTE_2.positions_by_hour[7]!.coordinates, text: 'Route 2' })

      // Route 1 takes 51,000 s (14.2 h): arrived at +15 h, while the heatmap goes on. So
      // have the others, all at the destination.
      act(() => initial.forecastHour.set(15))
      await nextFrame()
      expect(trucks(map)[0]).toEqual({ on: true, at: CHICAGO, text: 'Route 1 · arrived · +2 more' })

      act(() => initial.forecastHour.set(14))
      await nextFrame()
      expect(trucks(map)[0]?.text).not.toContain('arrived')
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

    it("draws each truck in its route's colour, centred on its position when alone", async () => {
      const { props: initial } = setup()
      act(() => initial.forecastHour.set(7))
      await nextFrame()

      Marker.instances.forEach((marker, index) => {
        expect(marker.element.firstElementChild).toHaveStyle({ backgroundColor: ROUTE_COLORS[index] })
        expect(marker.options).toMatchObject({ anchor: 'top', offset: ALONE })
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
      expect(placed().map((truck) => truck.at)).toEqual([DENVER, DENVER, DENVER])

      act(() => next.set(15))
      await nextFrame()
      expect(placed().map((truck) => truck.at)).toEqual([CHICAGO, CHICAGO, CHICAGO])
      // The trucks made for the new slider are the last three.
      expect(stacking().at(-3)?.tag).toBe('Route 1 · arrived · +2 more')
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

  describe('following the selected checkpoint', () => {
    // The map takes the page right of a 380 px side panel; the checkpoint panel opens
    // at its top-left, 320 px wide (map pixels 12..332 x 12..612).
    const MAP_ON_PAGE = { left: 380, top: 0, width: 1000, height: 800 }
    const PANEL_ON_PAGE = { left: 392, top: 12, width: 320, height: 600 }
    const IN_VIEW = { x: 600, y: 300 }
    const UNDER_PANEL = { x: 100, y: 300 }
    const CHECKPOINT = ROUTE_1.checkpoints[1]!
    const OTHER = ROUTE_1.checkpoints[2]!

    afterEach(() => vi.unstubAllGlobals())

    function placeOnPage(element: Element, box: { left: number; top: number; width: number; height: number }) {
      const rect = { ...box, x: box.left, y: box.top, right: box.left + box.width, bottom: box.top + box.height }
      vi.spyOn(element, 'getBoundingClientRect').mockReturnValue({ ...rect, toJSON: () => rect })
    }

    /** The map laid out on the page with the panel over it, and the checkpoint at `at` on screen. */
    function follow(at: { x: number; y: number }, mapOnPage = MAP_ON_PAGE, panelOnPage = PANEL_ON_PAGE) {
      const panel = document.createElement('section')
      placeOnPage(panel, panelOnPage)
      const view = setup({ covers: [{ current: panel }] })
      placeOnPage(screen.getByTestId('map'), mapOnPage)
      view.map.screenPosition = () => at
      const select = (checkpointId: string | null) => view.rerender({ selectedCheckpointId: checkpointId })
      return { ...view, panel, select }
    }

    it('leaves the map where it is when the selected checkpoint is in view', () => {
      const { map, select } = follow(IN_VIEW)

      select(CHECKPOINT.checkpoint_id)

      expect(map.callsOf('easeTo')).toEqual([])
    })

    it('moves a checkpoint under the panel to the middle of the map beside it, keeping the zoom', () => {
      const { map, select } = follow(UNDER_PANEL)

      select(CHECKPOINT.checkpoint_id)

      // Uncovered: 356..976 x 24..776, centre (666, 400): 166 px right of the map's centre.
      expect(map.callsOf('easeTo')).toEqual([
        ['easeTo', { center: [CHECKPOINT.longitude, CHECKPOINT.latitude], offset: [166, 0], animate: true }],
      ])
    })

    it('brings an off-screen checkpoint into view', () => {
      const { map, select } = follow({ x: -300, y: 1100 })

      select(CHECKPOINT.checkpoint_id)

      expect(map.callsOf('easeTo')).toHaveLength(1)
    })

    it('jumps instead of animating when the user prefers reduced motion', () => {
      vi.stubGlobal('matchMedia', (query: string) => ({ matches: query === '(prefers-reduced-motion: reduce)' }))
      const { map, select } = follow(UNDER_PANEL)

      select(CHECKPOINT.checkpoint_id)

      expect(map.callsOf('easeTo')).toEqual([['easeTo', expect.objectContaining({ animate: false })]])
    })

    it('does not move the map for a checkpoint clicked in view', () => {
      const { map, props: initial, select } = follow(IN_VIEW)
      map.renderedFeatures = [
        { layer: { id: LAYER.checkpoint }, properties: { checkpoint_id: CHECKPOINT.checkpoint_id } },
      ]

      act(() => map.emit('click', { point: IN_VIEW }))
      select(CHECKPOINT.checkpoint_id)

      expect(initial.onSelectCheckpoint).toHaveBeenCalledWith(CHECKPOINT.checkpoint_id)
      expect(map.callsOf('easeTo')).toEqual([])
    })

    it('moves only when the selected checkpoint changes', () => {
      const { map, panel, rerender, select } = follow(UNDER_PANEL)
      select(CHECKPOINT.checkpoint_id)

      act(() => map.setStyle({ version: 8, sources: {}, layers: [] }))
      act(() => map.emit('style.load'))
      rerender({ selectedCheckpointId: CHECKPOINT.checkpoint_id, covers: [{ current: panel }] })
      expect(map.callsOf('easeTo')).toHaveLength(1)

      select(OTHER.checkpoint_id)
      expect(map.callsOf('easeTo')).toHaveLength(2)
    })

    it('uses the panels it was given last', () => {
      const { map, panel, rerender } = follow(UNDER_PANEL)
      rerender({ covers: [] })

      rerender({ covers: [], selectedCheckpointId: CHECKPOINT.checkpoint_id })
      expect(map.callsOf('easeTo')).toEqual([])

      rerender({ covers: [{ current: panel }], selectedCheckpointId: OTHER.checkpoint_id })
      expect(map.callsOf('easeTo')).toHaveLength(1)
    })

    it('moves a checkpoint into the strip a short panel leaves on a phone', () => {
      // The map below the side panel, from 384 px down the page; the panel 200 px tall.
      const phone = { left: 0, top: 384, width: 390, height: 460 }
      const { map, select } = follow({ x: 100, y: 100 }, phone, { left: 12, top: 396, width: 366, height: 200 })

      select(CHECKPOINT.checkpoint_id)

      // Uncovered: 24..366 x 236..436, centre (195, 336): 106 px below the map's centre.
      expect(map.callsOf('easeTo')).toEqual([['easeTo', expect.objectContaining({ offset: [0, 106] })]])
    })

    it('leaves the map alone when the panel leaves no room for the checkpoint, as on a phone', () => {
      const phone = { left: 0, top: 384, width: 390, height: 460 }
      const { map, select } = follow({ x: 100, y: 200 }, phone, { left: 12, top: 396, width: 366, height: 436 })

      select(CHECKPOINT.checkpoint_id)

      expect(map.callsOf('easeTo')).toEqual([])
    })

    it('ignores a panel that is not shown, wherever its empty box is', () => {
      const { map, panel, select } = follow(UNDER_PANEL)
      // Right on the checkpoint (map pixels 100, 300), but with no size.
      placeOnPage(panel, { left: 480, top: 300, width: 0, height: 0 })

      select(CHECKPOINT.checkpoint_id)

      expect(map.callsOf('easeTo')).toEqual([])
    })

    it('does nothing when the checkpoint closes, or before the map has a size', () => {
      const { map, select } = follow(UNDER_PANEL, { left: 0, top: 0, width: 0, height: 0 })

      select(CHECKPOINT.checkpoint_id)
      select(null)

      expect(map.callsOf('easeTo')).toEqual([])
    })
  })

  it('removes the map on unmount', () => {
    const view = render(<MapView {...props({ result: null as AnalyzeTripResponse | null })} />)

    view.unmount()

    expect(MapLibreMap.instances[0]!.removed).toBe(true)
  })
})
