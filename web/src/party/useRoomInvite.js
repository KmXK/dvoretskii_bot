import { useEffect, useRef } from 'react'
import { useSearchParams } from 'react-router-dom'

export function useRoomInvite({ room, act, busy, offline }, ready) {
  const [params, setParams] = useSearchParams()
  const consumed = useRef(false)
  useEffect(() => {
    const code = params.get('code')
    if (!code) {
      consumed.current = false
      return
    }
    if (consumed.current || !ready || busy || offline || !/^[A-Z2-9]{6}$/.test(code)) return
    consumed.current = true
    const next = new URLSearchParams(params)
    next.delete('code')
    setParams(next, { replace: true })
    if (!room) act('join', { code })
  }, [params, setParams, ready, busy, offline, room, act])
}
