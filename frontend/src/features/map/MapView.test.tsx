import { act, render } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { ANALYSIS, withRoutes } from '../../test/analysis'
import { MapLibreMap, Popup } from '../../test/fakeMapLibre'
import type { AnalyzeTripResponse } from '../../types/api'
import { MapView, type MapViewProps } from './MapView'
import { LABEL_MIN_ZOOM, LAYER, SOURCE } from './overlayLayers'
import { RISK_STYLES } from './risk'

vi.mock('maplibre-gl', () => import('../../test/fakeMapLibre'))
vi.mock('maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url', () => ({ default: '/worker.js' }))

function props(overrides: Partial<MapViewProps> = {}): MapViewProps {
  return {
    result: ANALYSIS,
    selectedRouteId: 'route_1',
    selectedCheckpointId: null,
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
  return { map, rerender, props: initial }
}

function features(map: MapLibreMap, source: string) {
  const data = map.sources.get(source)?.data as { features: Array<{ properties: Record<string, unknown> }> } | undefined
  if (data === undefined) throw new Error(`Source ${source} does not exist`)
  return data.features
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

    expect(map.callsOf('setData')).toHaveLength(2)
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
    expect(map.callsOf('setData')).toHaveLength(4)
    expect(features(map, SOURCE.routes)).toHaveLength(2)
    expect(map.callsOf('fitBounds')).toHaveLength(2)

    rerender({ result: null, selectedRouteId: null })
    expect(features(map, SOURCE.routes)).toEqual([])
    expect(features(map, SOURCE.checkpoints)).toEqual([])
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
    expect(map.callsOf('setData')).toHaveLength(2)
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

  it('removes the map on unmount', () => {
    const view = render(<MapView {...props({ result: null as AnalyzeTripResponse | null })} />)

    view.unmount()

    expect(MapLibreMap.instances[0]!.removed).toBe(true)
  })
})
