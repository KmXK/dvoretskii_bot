import { useState, useCallback, useRef, useEffect } from 'react'
import { useAuth } from '../context/useAuth'
import { useToast } from '../context/useToast'
import { api } from '../api/client'
import { useRoomPoll } from '../party/useRoomPoll'
import { phone, play } from './local'

const endpoint = '/api/crocodile'

export function useGame(preview) {
  const { firstName, userId } = useAuth()
  const toast = useToast()
  const key = 'crocodile:' + userId
  const [local, setLocal] = useState(() => {
    try { return JSON.parse(sessionStorage.getItem(key)) } catch { return null }
  })
  const [data, setData] = useState(null)
  const [busy, setBusy] = useState(false)
  const [offline, setOffline] = useState(false)
  const seq = useRef(0)
  const posting = useRef(false)
  const room = local || data?.room
  const request = useCallback(async body => {
    if (posting.current) return false
    const id = ++seq.current
    if (body) {
      posting.current = true
      setBusy(true)
    }
    try {
      const result = await (body ? api.post(endpoint, body) : api.get(endpoint))
      if (seq.current !== id) return false
      if (result.room?.phase === 'play') result.room.deadline = Date.now() + result.room.remaining * 1000
      setData(result)
      setOffline(false)
      return true
    } catch (e) {
      if (id !== seq.current) return false
      if (body) toast.error(e.status ? e.message : 'Нет связи с сервером')
      if (!e.status || e.status >= 500) setOffline(true)
      return false
    } finally {
      if (body) {
        posting.current = false
        setBusy(false)
      }
    }
  }, [toast])
  useRoomPoll(request, { enabled: !local && !preview, interval: room ? 1100 : offline || !data ? 4000 : null })
  useEffect(() => {
    try {
      if (local) sessionStorage.setItem(key, JSON.stringify(local))
      else sessionStorage.removeItem(key)
    } catch { /* Optional inside WebViews. */ }
  }, [key, local])
  const onPhone = !!local
  useEffect(() => {
    if (room?.phase !== 'play') return
    const timer = setTimeout(() => {
      if (onPhone) setLocal(r => r && play(r, 'tick'))
      else request()
    }, Math.max(0, room.deadline - Date.now()) + 15)
    return () => clearTimeout(timer)
  }, [room?.phase, room?.deadline, onPhone, request])
  async function act(action, extra = {}) {
    if (action === 'phone') setLocal(phone(firstName))
    else if (local) setLocal(r => r && play(r, action, extra))
    else return request({ action, code: room?.code, stage: room?.stage, ...extra })
    return true
  }
  return { room, busy, offline: !local && offline, act, host: room && room.me === room.host, invite: data?.invite, preview }
}
