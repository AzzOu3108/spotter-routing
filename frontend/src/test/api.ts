import { vi } from 'vitest'

export function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

export type FetchHandler = (url: URL, init: RequestInit) => Response | Promise<Response>

/** Replace `fetch` with a handler that sees the parsed URL; returns the mock to inspect calls. */
export function stubFetch(handler: FetchHandler) {
  const mock = vi.fn(async (input: string, init: RequestInit = {}) => handler(new URL(input, 'http://localhost'), init))
  vi.stubGlobal('fetch', mock)
  return mock
}

/** A response that never comes; it fails like a real fetch when the request is aborted. */
export function untilAborted(init: RequestInit): Promise<Response> {
  return new Promise((_resolve, reject) => {
    init.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError')))
  })
}

/** A promise with its resolve function, to answer a request when the test decides. */
export function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((r) => {
    resolve = r
  })
  return { promise, resolve }
}

/** The calls `mock` received for `path`, as parsed URLs and their init. */
export function callsTo(mock: ReturnType<typeof stubFetch>, path: string) {
  return mock.mock.calls
    .map(([input, init]) => ({ url: new URL(input, 'http://localhost'), init: init ?? {} }))
    .filter(({ url }) => url.pathname === path)
}
