/**
 * The one way the app talks to the backend.
 *
 * Every backend error has the shape `{"error": {"code", "message", "fields"?}}`
 * (backend/README.md). Requests go to the same origin (`/api/...`); in development
 * Vite proxies them to Django, so no key or secret ever reaches the browser.
 */

export const DEFAULT_TIMEOUT_MS = 15_000

/** What kind of failure an `ApiError` is, so the UI can choose what to show. */
export type ApiErrorKind = 'validation' | 'client' | 'server'

export interface ApiErrorBody {
  error: {
    code: string
    message: string
    fields?: Record<string, string[]>
  }
}

/** The backend answered with an error status. */
export class ApiError extends Error {
  override readonly name = 'ApiError'
  readonly status: number
  readonly code: string
  /** Field-level problems for a 400, keyed like `origin.lat`. */
  readonly fields: Record<string, string[]>

  constructor(status: number, code: string, message: string, fields: Record<string, string[]> = {}) {
    super(message)
    this.status = status
    this.code = code
    this.fields = fields
  }

  /** 400 = invalid input, other 4xx (such as 422 no route) = client, 5xx = server. */
  get kind(): ApiErrorKind {
    if (this.status === 400) return 'validation'
    return this.status >= 500 ? 'server' : 'client'
  }
}

/** The backend could not be reached (offline, DNS, refused connection). */
export class NetworkError extends Error {
  override readonly name = 'NetworkError'
}

/** The backend did not answer within the timeout. */
export class TimeoutError extends Error {
  override readonly name = 'TimeoutError'
}

export interface RequestOptions {
  method?: 'GET' | 'POST'
  /** Sent as JSON. */
  body?: unknown
  /** Query parameters, added to the path. */
  query?: Record<string, string>
  timeoutMs?: number
  /** Cancels the request; the caller then gets the signal's own AbortError. */
  signal?: AbortSignal
}

/** Send a request to the backend and return its JSON body. */
export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, query, timeoutMs = DEFAULT_TIMEOUT_MS, signal } = options
  const url = query ? `${path}?${new URLSearchParams(query).toString()}` : path
  if (signal?.aborted) throw signal.reason

  const controller = new AbortController()
  let timedOut = false
  const timer = setTimeout(() => {
    timedOut = true
    controller.abort()
  }, timeoutMs)
  const forwardAbort = () => controller.abort(signal?.reason)
  signal?.addEventListener('abort', forwardAbort, { once: true })

  try {
    let response: Response
    try {
      response = await fetch(url, {
        method,
        headers: body === undefined ? { Accept: 'application/json' } : jsonHeaders,
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: controller.signal,
      })
    } catch (error) {
      if (timedOut) throw new TimeoutError(`The server did not answer within ${timeoutMs / 1000} s`)
      if (signal?.aborted) throw signal.reason ?? error
      throw new NetworkError('The server could not be reached. Check your connection and try again.')
    }

    const payload = await readJson(response)
    if (!response.ok) throw toApiError(response.status, payload)
    return payload as T
  } finally {
    clearTimeout(timer)
    signal?.removeEventListener('abort', forwardAbort)
  }
}

const jsonHeaders = { Accept: 'application/json', 'Content-Type': 'application/json' }

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json()
  } catch {
    return undefined // an empty or non-JSON body, such as a proxy's HTML error page
  }
}

function toApiError(status: number, payload: unknown): ApiError {
  if (isErrorBody(payload)) {
    const { code, message, fields } = payload.error
    return new ApiError(status, code, message, fields ?? {})
  }
  const message =
    status >= 500
      ? 'The server is unavailable right now. Please try again in a moment.'
      : `The request failed (HTTP ${status}).`
  return new ApiError(status, 'http_error', message)
}

function isErrorBody(payload: unknown): payload is ApiErrorBody {
  if (typeof payload !== 'object' || payload === null || !('error' in payload)) return false
  const error = (payload as { error: unknown }).error
  return (
    typeof error === 'object' &&
    error !== null &&
    typeof (error as { code?: unknown }).code === 'string' &&
    typeof (error as { message?: unknown }).message === 'string'
  )
}
