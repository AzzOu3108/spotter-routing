import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, NetworkError, TimeoutError, apiRequest } from './client'

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

function mockFetch(implementation: (url: string, init: RequestInit) => Promise<Response>) {
  const fetchMock = vi.fn(implementation)
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('apiRequest', () => {
  it('returns the JSON body of a successful response', async () => {
    const fetchMock = mockFetch(async () => jsonResponse(200, { status: 'ok' }))

    await expect(apiRequest('/api/health/')).resolves.toEqual({ status: 'ok' })
    const [url, init] = fetchMock.mock.calls[0]!
    expect(url).toBe('/api/health/')
    expect(init.method).toBe('GET')
    expect(init.body).toBeUndefined()
  })

  it('sends a body as JSON and adds query parameters', async () => {
    const fetchMock = mockFetch(async () => jsonResponse(200, {}))

    await apiRequest('/api/trips/analyze/', { method: 'POST', body: { load_weight_lb: 35000 } })
    await apiRequest('/api/geocode/', { query: { q: 'Springfield, MO' } })

    const [, post] = fetchMock.mock.calls[0]!
    expect(post.method).toBe('POST')
    expect(post.body).toBe('{"load_weight_lb":35000}')
    expect(post.headers).toMatchObject({ 'Content-Type': 'application/json' })
    expect(fetchMock.mock.calls[1]![0]).toBe('/api/geocode/?q=Springfield%2C+MO')
  })

  it('turns a 400 into a validation error with its field messages', async () => {
    mockFetch(async () =>
      jsonResponse(400, {
        error: {
          code: 'invalid_request',
          message: 'Choose a place in the United States',
          fields: { origin: ['Choose a place in the United States'] },
        },
      }),
    )

    const error = await apiRequest('/api/trips/analyze/').catch((e: unknown) => e)

    expect(error).toBeInstanceOf(ApiError)
    const apiError = error as ApiError
    expect(apiError.kind).toBe('validation')
    expect(apiError.status).toBe(400)
    expect(apiError.code).toBe('invalid_request')
    expect(apiError.message).toBe('Choose a place in the United States')
    expect(apiError.fields).toEqual({ origin: ['Choose a place in the United States'] })
  })

  it.each([
    [422, 'no_route', 'client'],
    [404, 'not_found', 'client'],
    [502, 'provider_error', 'server'],
    [503, 'provider_unavailable', 'server'],
  ])('maps HTTP %i (%s) to a %s error', async (status, code, kind) => {
    mockFetch(async () => jsonResponse(status, { error: { code, message: 'Backend message' } }))

    const error = (await apiRequest('/api/x/').catch((e: unknown) => e)) as ApiError

    expect(error.kind).toBe(kind)
    expect(error.code).toBe(code)
    expect(error.message).toBe('Backend message')
    expect(error.fields).toEqual({})
  })

  it('gives a readable message when an error body is not the API format', async () => {
    mockFetch(async () => new Response('<html>Bad Gateway</html>', { status: 502 }))

    const error = (await apiRequest('/api/x/').catch((e: unknown) => e)) as ApiError

    expect(error.kind).toBe('server')
    expect(error.code).toBe('http_error')
    expect(error.message).toMatch(/server is unavailable/)
  })

  it('reports an unreachable server as a network error', async () => {
    mockFetch(async () => {
      throw new TypeError('Failed to fetch')
    })

    await expect(apiRequest('/api/x/')).rejects.toBeInstanceOf(NetworkError)
  })

  it('gives up after the timeout', async () => {
    vi.useFakeTimers()
    mockFetch(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init.signal?.addEventListener('abort', () => reject(new DOMException('', 'AbortError')))
        }),
    )

    const result = apiRequest('/api/x/', { timeoutMs: 2000 }).catch((e: unknown) => e)
    await vi.advanceTimersByTimeAsync(2000)

    const error = await result
    expect(error).toBeInstanceOf(TimeoutError)
    expect((error as TimeoutError).message).toBe('The server did not answer within 2 s')
  })

  it('passes a caller cancellation through unchanged', async () => {
    mockFetch(
      (_url, init) =>
        new Promise((_resolve, reject) => {
          init.signal?.addEventListener('abort', () => reject(new DOMException('', 'AbortError')))
        }),
    )
    const controller = new AbortController()
    const reason = new DOMException('Replaced by a newer search', 'AbortError')

    const result = apiRequest('/api/x/', { signal: controller.signal }).catch((e: unknown) => e)
    controller.abort(reason)

    expect(await result).toBe(reason)
  })

  it('does not send a request that was cancelled before it started', async () => {
    const fetchMock = mockFetch(async () => jsonResponse(200, {}))
    const controller = new AbortController()
    const reason = new Error('cancelled')
    controller.abort(reason)

    await expect(apiRequest('/api/x/', { signal: controller.signal })).rejects.toBe(reason)
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('stops listening to the caller signal once the request is done', async () => {
    mockFetch(async () => jsonResponse(200, {}))
    const controller = new AbortController()
    const remove = vi.spyOn(controller.signal, 'removeEventListener')

    await apiRequest('/api/x/', { signal: controller.signal })

    expect(remove).toHaveBeenCalledWith('abort', expect.any(Function))
  })
})
