import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../api/client'
import { useAuth } from '../context/useAuth'
import { useToast } from '../context/useToast'
import { localAction, singlePhone } from './local'

const endpoint = '/api/alias'

function restore(key) {
  try {
    const saved = JSON.parse(sessionStorage.getItem(key))
    return saved?.selected ? saved : null
  } catch { return null }
}

function readHistory(key) {
  try { return JSON.parse(localStorage.getItem(key)) || [] } catch { return [] }
}

export function useAlias() {
  const toast = useToast()
  const { userId, firstName } = useAuth()
  const key = 'alias:phone:' + userId
  const historyKey = key + ':history'
  const [local, setLocal] = useState(() => restore(key))
  const [state, setState] = useState(null)
  const [packs, setPacks] = useState(null)
  const [busy, setBusy] = useState(false)
  const [offline, setOffline] = useState(false)
  const seq = useRef(0)
  const posting = useRef(false)
  const room = local || state?.room
  const playing = room?.phase === 'play'
  const inRoom = !!room
  const loaded = !!state
  const onPhone = !!local

  const request = useCallback(async body => {
    if (posting.current) return false
    const id = ++seq.current
    if (body) {
      posting.current = true
      setBusy(true)
    }
    try {
      const result = await (body ? api.post(endpoint, body) : api.get(endpoint))
      if (id !== seq.current) return false
      if (result.room?.phase === 'play') result.room.deadline = Date.now() + result.room.remaining * 1000
      setState(result)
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

  const library = useCallback(async body => {
    try {
      setPacks(await (body ? api.post(endpoint + '/packs', body) : api.get(endpoint + '/packs')))
      return true
    } catch (e) {
      toast.error(e.status ? e.message : 'Не удалось загрузить паки')
      return false
    }
  }, [toast])

  useEffect(() => {
    let timer, closed
    async function load() {
      if (!await library() && !closed) timer = setTimeout(load, 5000)
    }
    load()
    return () => { closed = true; clearTimeout(timer) }
  }, [library])

  useEffect(() => {
    if (onPhone) return
    let timer, closed
    async function poll() {
      await request()
      if (!closed && (inRoom || !loaded || offline)) timer = setTimeout(poll, inRoom ? 1200 : 4000)
    }
    function refresh() { if (!document.hidden) request() }
    poll()
    document.addEventListener('visibilitychange', refresh)
    return () => {
      closed = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [request, inRoom, onPhone, offline, loaded])

  useEffect(() => {
    try {
      if (local) sessionStorage.setItem(key, JSON.stringify(local))
      else sessionStorage.removeItem(key)
    } catch { /* Storage is optional in embedded browsers. */ }
  }, [key, local])

  useEffect(() => {
    if (local?.recent?.length) {
      try { localStorage.setItem(historyKey, JSON.stringify(local.recent)) } catch { /* Optional. */ }
    }
  }, [historyKey, local?.recent])

  useEffect(() => {
    if (!playing) return
    const timer = setTimeout(() => {
      if (onPhone) setLocal(r => localAction(r, 'tick', {}, null, Date.now()))
      else request()
    }, Math.max(0, room.deadline - Date.now()) + 15)
    return () => clearTimeout(timer)
  }, [playing, room?.deadline, onPhone, request])

  const allPacks = { ...packs?.builtins, ...(local ? packs?.library : room?.offers) }
  async function act(action, extra = {}) {
    if (action === 'phone') setLocal(singlePhone(extra.selected, firstName, readHistory(historyKey)))
    else if (local) setLocal(r => localAction(r, action, extra, allPacks, Date.now()))
    else return request({ action, code: room?.code, stage: room?.stage, ...extra })
    return true
  }
  return { room, packs, allPacks, invite: state?.invite, busy, offline: !local && offline, act, library,
    loading: (!state && !local && !offline) || !packs, host: room && room.me === room.host }
}
