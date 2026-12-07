import { act, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import App from './App'
import { MAP_STYLE_URL } from './lib/config'

// jsdom has no WebGL, so MapLibre is replaced by a fake that records how it is used.
const mapState = vi.hoisted(() => ({
  instances: [] as Array<{
    options: Record<string, unknown>
    handlers: Record<string, () => void>
    removed: boolean
  }>,
  failConstruction: false,
}))

vi.mock('maplibre-gl', () => ({
  setWorkerUrl: vi.fn(),
  NavigationControl: class {},
  MapLibreMap: class {
    handlers: Record<string, () => void> = {}
    record: (typeof mapState.instances)[number]
    constructor(options: Record<string, unknown>) {
      if (mapState.failConstruction) throw new Error('Failed to initialize WebGL')
      this.record = { options, handlers: this.handlers, removed: false }
      mapState.instances.push(this.record)
    }
    addControl() {
      return this
    }
    on(event: string, handler: () => void) {
      this.handlers[event] = handler
      return this
    }
    remove() {
      this.record.removed = true
    }
  },
}))
vi.mock('maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url', () => ({ default: '/worker.js' }))

function healthy() {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => new Response('{"status":"ok"}', { status: 200 })),
  )
}

beforeEach(() => {
  mapState.instances = []
  mapState.failConstruction = false
})

afterEach(() => vi.unstubAllGlobals())

describe('App', () => {
  it('shows the side panel and a map of the US with the keyless style', async () => {
    healthy()
    render(<App />)

    expect(screen.getByRole('heading', { name: 'Weather-Aware Truck Routing' })).toBeVisible()
    expect(screen.getByRole('region', { name: 'Trip details' })).toBeInTheDocument()
    expect(screen.getByRole('main', { name: 'Map' })).toContainElement(screen.getByTestId('map'))
    const [map] = mapState.instances
    expect(map?.options).toMatchObject({ style: MAP_STYLE_URL, zoom: 3.6 })
    expect(map?.options.container).toBe(screen.getByTestId('map'))
    expect(await screen.findByText('Server connected')).toBeVisible()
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

  it('keeps the page and shows a notice when map tiles fail to load', async () => {
    healthy()
    render(<App />)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()

    act(() => mapState.instances[0]?.handlers.error?.())

    expect(screen.getByRole('alert')).toHaveTextContent('Some map tiles could not be loaded')
    expect(screen.getByRole('heading', { name: 'Weather-Aware Truck Routing' })).toBeVisible()
  })

  it('explains when the browser cannot draw the map', async () => {
    healthy()
    mapState.failConstruction = true
    render(<App />)

    expect(await screen.findByRole('alert')).toHaveTextContent('WebGL is not available')
  })

  it('removes the map when the page unmounts', async () => {
    healthy()
    const { unmount } = render(<App />)
    await waitFor(() => expect(mapState.instances).toHaveLength(1))

    unmount()

    expect(mapState.instances[0]?.removed).toBe(true)
  })
})
