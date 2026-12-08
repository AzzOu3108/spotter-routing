/**
 * A stand-in for `maplibre-gl` in tests (jsdom has no WebGL). It records how the app
 * uses the map, so tests can check which calls a change makes:
 *
 *   vi.mock('maplibre-gl', () => import('../test/fakeMapLibre'))
 */
type Handler = (event?: unknown) => void

export interface FakeLayer {
  id: string
  type: string
  filter?: unknown
  minzoom?: number
  paint: Record<string, unknown>
  layout: Record<string, unknown>
}

export interface FakeFeature {
  layer: { id: string }
  properties: Record<string, unknown>
}

export class MapLibreMap {
  static instances: MapLibreMap[] = []
  static failConstruction = false
  /** Layers of the base map style, under the app's own; a symbol layer holds place names. */
  static baseLayers: { id: string; type: string }[] = [
    { id: 'base-land', type: 'fill' },
    { id: 'base-place-names', type: 'symbol' },
  ]

  readonly options: Record<string, unknown>
  readonly handlers: Record<string, Handler[]> = {}
  readonly sources = new Map<string, { data: unknown }>()
  readonly layers = new Map<string, FakeLayer>()
  /** Truck markers on the map. */
  readonly markers = new Set<Marker>()
  /** The current style's own layers (a new style replaces them). */
  private baseLayers = [...MapLibreMap.baseLayers]
  /** Every layer id, the style's and the app's, bottom to top. */
  private order = MapLibreMap.baseLayers.map(({ id }) => id)
  /** Every state-changing call, in order: [method, ...arguments]. */
  readonly calls: unknown[][] = []
  /** What queryRenderedFeatures returns, filtered by the layers asked for. */
  renderedFeatures: FakeFeature[] = []
  /** Where a place is on screen, in pixels from the map's top-left corner (what project returns). */
  screenPosition: (lngLat: [number, number]) => { x: number; y: number } = ([longitude, latitude]) => ({
    // A plain projection, 10 px a degree: places far apart are far apart on screen.
    x: (longitude + 180) * 10,
    y: (90 - latitude) * 10,
  })
  removed = false
  private readonly canvas = document.createElement('canvas')

  constructor(options: Record<string, unknown>) {
    if (MapLibreMap.failConstruction) throw new Error('Failed to initialize WebGL')
    this.options = options
    MapLibreMap.instances.push(this)
  }

  static reset() {
    MapLibreMap.instances = []
    MapLibreMap.failConstruction = false
    Popup.instances = []
    Marker.instances = []
  }

  /** Fire a map event, as MapLibre would. */
  emit(event: string, payload?: unknown) {
    for (const handler of this.handlers[event] ?? []) handler(payload)
  }

  /** The calls of one kind, such as 'setData'. */
  callsOf(method: string) {
    return this.calls.filter(([name]) => name === method)
  }

  addControl() {
    return this
  }
  on(event: string, handler: Handler) {
    ;(this.handlers[event] ??= []).push(handler)
    return this
  }
  off(event: string, handler: Handler) {
    this.handlers[event] = (this.handlers[event] ?? []).filter((registered) => registered !== handler)
    return this
  }
  addSource(id: string, spec: { data: unknown }) {
    // MapLibre refuses a second source or layer with the same id.
    if (this.sources.has(id)) throw new Error(`There is already a source with ID "${id}"`)
    this.sources.set(id, { data: spec.data })
  }
  getSource(id: string) {
    const source = this.sources.get(id)
    if (source === undefined) return undefined
    return {
      setData: (data: unknown) => {
        source.data = data
        this.calls.push(['setData', id, data])
      },
    }
  }
  addLayer(layer: Partial<FakeLayer> & { id: string; type: string }, beforeId?: string) {
    if (this.layers.has(layer.id)) throw new Error(`Layer "${layer.id}" already exists`)
    const added: FakeLayer = { ...layer, paint: { ...layer.paint }, layout: { ...layer.layout } }
    this.calls.push(['addLayer', layer.id, beforeId])
    const index = beforeId === undefined ? this.order.length : this.order.indexOf(beforeId)
    if (index === -1) throw new Error(`Layer "${beforeId}" does not exist`)
    this.order.splice(index, 0, layer.id)
    this.layers.set(layer.id, added)
  }
  /** The style's layers, bottom to top. */
  getStyle() {
    return {
      layers: this.order.map((id) => ({ id, type: this.layers.get(id)?.type ?? this.baseType(id) })),
    }
  }
  /** Every layer id, bottom to top, as drawn. */
  layerOrder() {
    return [...this.order]
  }
  getLayer(id: string) {
    return this.layers.get(id)
  }
  setPaintProperty(id: string, name: string, value: unknown) {
    this.calls.push(['setPaintProperty', id, name, value])
    this.layer(id).paint[name] = value
  }
  setLayoutProperty(id: string, name: string, value: unknown) {
    this.calls.push(['setLayoutProperty', id, name, value])
    this.layer(id).layout[name] = value
  }
  setFilter(id: string, filter: unknown) {
    this.calls.push(['setFilter', id, filter])
    this.layer(id).filter = filter
  }
  fitBounds(bounds: unknown, options: unknown) {
    this.calls.push(['fitBounds', bounds, options])
  }
  easeTo(options: unknown) {
    this.calls.push(['easeTo', options])
    return this
  }
  project(lngLat: [number, number]) {
    return this.screenPosition(lngLat)
  }
  setStyle(style: unknown, options?: unknown) {
    this.calls.push(['setStyle', style, options])
    this.sources.clear()
    this.layers.clear()
    const { layers = [] } = style as { layers?: { id: string; type: string }[] }
    this.baseLayers = layers.map(({ id, type }) => ({ id, type }))
    this.order = this.baseLayers.map(({ id }) => id)
  }
  queryRenderedFeatures(_point: unknown, options: { layers: string[] }) {
    return this.renderedFeatures.filter((feature) => options.layers.includes(feature.layer.id))
  }
  getCanvas() {
    return this.canvas
  }
  remove() {
    this.removed = true
  }

  private baseType(id: string): string {
    const base = this.baseLayers.find((layer) => layer.id === id)
    if (base === undefined) throw new Error(`Layer ${id} is not in the style`)
    return base.type
  }

  private layer(id: string): FakeLayer {
    const layer = this.layers.get(id)
    if (layer === undefined) throw new Error(`Layer ${id} does not exist`)
    return layer
  }
}

export class Popup {
  static instances: Popup[] = []
  text: string | null = null
  open = false

  constructor() {
    Popup.instances.push(this)
  }
  setLngLat() {
    return this
  }
  setText(text: string) {
    this.text = text
    return this
  }
  addTo() {
    this.open = true
    return this
  }
  remove() {
    this.open = false
    return this
  }
}

export class Marker {
  static instances: Marker[] = []
  readonly element: HTMLElement
  readonly options: Record<string, unknown>
  lngLat: [number, number] | null = null
  map: MapLibreMap | null = null
  /** Every position it was given, in order. */
  readonly moves: [number, number][] = []
  /** How often it was added to a map (MapLibre re-attaches the element each time). */
  addCount = 0

  constructor(options: { element: HTMLElement } & Record<string, unknown>) {
    this.element = options.element
    this.options = options
    Marker.instances.push(this)
  }
  setLngLat(lngLat: [number, number]) {
    this.lngLat = lngLat
    this.moves.push(lngLat)
    return this
  }
  setOffset(offset: [number, number]) {
    this.options.offset = offset
    return this
  }
  getElement() {
    return this.element
  }
  addTo(map: MapLibreMap) {
    // Like MapLibre, which needs a position first.
    if (this.lngLat === null) throw new Error('Marker has no position')
    map.markers.add(this)
    this.map = map
    this.addCount++
    return this
  }
  remove() {
    this.map?.markers.delete(this)
    this.map = null
    return this
  }
}

export class NavigationControl {}

export function setWorkerUrl() {}
