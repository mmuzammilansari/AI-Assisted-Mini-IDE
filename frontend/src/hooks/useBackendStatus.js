import { useCallback, useEffect, useState } from 'react'
import { checkHealth } from '../api/compilerApi'

const POLL_INTERVAL = 10000

/** Polls the backend health endpoint. `connected` is null until the first answer. */
export default function useBackendStatus() {
  const [connected, setConnected] = useState(null)

  const refresh = useCallback(async () => {
    const controller = new AbortController()
    const timer = window.setTimeout(() => controller.abort(), 4000)
    try {
      setConnected(await checkHealth(controller.signal))
    } catch {
      setConnected(false)
    } finally {
      window.clearTimeout(timer)
    }
  }, [])

  useEffect(() => {
    refresh()
    const timer = window.setInterval(refresh, POLL_INTERVAL)
    return () => window.clearInterval(timer)
  }, [refresh])

  return { connected, refresh }
}
