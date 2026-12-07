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

  readonly options: Record<string, unknown>
  readonly handlers: Record<string, Handler[]> = {}
  readonly sources = new Map<string, { data: unknown }>()
  readonly layers = new Map<string, FakeLayer>()
  /** Every state-changing call, in order: [method, ...arguments]. */
  readonly calls: unknown[][] = []
  /** What queryRenderedFeatures returns, filtered by the layers asked for. */
  renderedFeatures: FakeFeature[] = []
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
  addLayer(layer: Partial<FakeLayer> & { id: string; type: string }) {
    if (this.layers.has(layer.id)) throw new Error(`Layer "${layer.id}" already exists`)
    this.layers.set(layer.id, { ...layer, paint: { ...layer.paint }, layout: { ...layer.layout } })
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
  setStyle(style: unknown, options?: unknown) {
    this.calls.push(['setStyle', style, options])
    this.sources.clear()
    this.layers.clear()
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

export class NavigationControl {}

export function setWorkerUrl() {}
