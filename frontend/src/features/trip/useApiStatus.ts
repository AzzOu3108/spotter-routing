import { useEffect, useState } from 'react'
import { getHealth } from '../../api/health'

export type ApiStatus = 'checking' | 'online' | 'offline'

/** Checks once, on mount, that the backend answers `/api/health/`. */
export function useApiStatus(): ApiStatus {
  const [status, setStatus] = useState<ApiStatus>('checking')

  useEffect(() => {
    const controller = new AbortController()
    getHealth(controller.signal)
      .then(() => setStatus('online'))
      .catch(() => {
        if (!controller.signal.aborted) setStatus('offline')
      })
    return () => controller.abort()
  }, [])

  return status
}
