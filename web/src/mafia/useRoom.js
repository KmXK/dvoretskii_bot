import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { useToast } from '../context/useToast'

export function useRoom() {
  const toast = useToast()
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState(false)
  const [offline, setOffline] = useState(false)
  const writing = useRef(false)
  const since = useRef('')
  const serial = useRef(0)
  const room = data?.room

  const request = useCallback(async (body, initial = false) => {
    if (writing.current) return false
    const id = ++serial.current
    if (body) {
      writing.current = true
      setBusy(true)
    }
    try {
      const result = body ? await api.post('/api/mafia', body)
        : await api.get(initial ? '/api/mafia?rules=1' : '/api/mafia?since=' + since.current)
      if (id !== serial.current) return false
      setOffline(false)
      if (result.unchanged) return true
      since.current = result.room ? result.room.code + '-' + result.room.version : ''
      setData(prev => ({ rules: prev?.rules, ...result }))
      return true
    } catch (error) {
      if (id !== serial.current) return false
      if (body) toast.error(error.status ? error.message : 'Не удалось связаться с сервером')
      if (!body || !error.status || error.status >= 500) setOffline(true)
      return false
    } finally {
      if (body) {
        writing.current = false
        setBusy(false)
      }
    }
  }, [toast])

  const initial = !data
  const inRoom = !!room
  useEffect(() => {
    let timer
    let disposed = false
    async function poll() {
      clearTimeout(timer)
      if (!document.hidden) await request(null, initial)
      if (!disposed) timer = setTimeout(poll, inRoom ? 2000 : 8000)
    }
    poll()
    document.addEventListener('visibilitychange', poll)
    return () => {
      disposed = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', poll)
    }
  }, [initial, inRoom, request])

  function act(action, extra) {
    return request({ action, code: room?.code, version: room?.version, dealt: room?.dealt, ...extra })
  }

  return { ...data, busy, offline, act }
}
