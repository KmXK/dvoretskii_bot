import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { useToast } from '../context/useToast'

export function useSpy(enabled) {
  const toast = useToast()
  const [data, setData] = useState(null)
  const [offline, setOffline] = useState(false)
  const [busy, setBusy] = useState(false)
  const version = useRef(0)
  const sending = useRef(false)
  const room = data?.room

  const request = useCallback(async (body) => {
    if (sending.current) return false
    const id = ++version.current
    if (body) {
      sending.current = true
      setBusy(true)
    }
    try {
      const result = body
        ? await api.post('/api/spy', body)
        : await api.get('/api/spy')
      if (version.current !== id) return false
      setOffline(false)
      setData(result)
      return true
    } catch (error) {
      if (version.current !== id) return false
      if (body) toast.error(error.status ? error.message : 'Нет связи с сервером')
      if (!body || !error.status || error.status >= 500) setOffline(true)
      return false
    } finally {
      if (body) {
        sending.current = false
        setBusy(false)
      }
    }
  }, [toast])

  const inRoom = !!room
  useEffect(() => {
    if (!enabled) return
    let timer
    let disposed = false
    async function poll() {
      await request()
      if (!disposed) timer = setTimeout(poll, inRoom ? 1500 : 5000)
    }
    function refresh() {
      if (!document.hidden) request()
    }
    poll()
    document.addEventListener('visibilitychange', refresh)
    return () => {
      disposed = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [request, inRoom, enabled])

  function act(action, extra) {
    return request({ action, code: room?.code, stage: room?.stage, ...extra })
  }

  return { data, offline, busy, act }
}
