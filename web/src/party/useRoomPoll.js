import { useEffect } from 'react'

// A hidden tab must not keep an abandoned room alive. A null interval
// requests just the first snapshot and refreshes when the tab returns.
export function useRoomPoll(request, { enabled, interval, initial = false }) {
  useEffect(() => {
    if (!enabled) return
    let timer
    let generation = 0

    async function refresh() {
      const current = ++generation
      clearTimeout(timer)
      if (document.hidden) return
      await request(null, initial)
      if (current === generation && interval != null) timer = setTimeout(refresh, interval)
    }

    refresh()
    document.addEventListener('visibilitychange', refresh)
    return () => {
      generation++
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [enabled, initial, interval, request])
}
