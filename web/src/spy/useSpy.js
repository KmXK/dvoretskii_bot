import { useCallback, useRef, useState } from 'react'
import { useRoomPoll } from '../party/useRoomPoll'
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

  useRoomPoll(request, { enabled, interval: room ? 1500 : 5000 })

  function act(action, extra) {
    return request({ action, code: room?.code, stage: room?.stage, ...extra })
  }

  return { data, offline, busy, act }
}
