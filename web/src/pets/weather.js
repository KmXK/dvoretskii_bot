import { useEffect, useState } from 'react'

const lifetime = 15 * 60 * 1000
let last
async function forecast(signal) {
  if (last && Date.now() - last.time < lifetime) return last
  const response = await fetch(
    'https://api.open-meteo.com/v1/forecast?latitude=53.9&longitude=27.56&current=temperature_2m,weather_code,is_day',
    { signal, referrerPolicy: 'no-referrer' },
  )
  if (!response.ok) throw Error()
  const { current } = await response.json()
  const { weather_code: c, temperature_2m: t, is_day } = current
  if (!Number.isFinite(t) || !Number.isInteger(c)) throw Error()
  const type =
    c >= 95
      ? 'Гроза'
      : (c >= 71 && c <= 77) || c === 85 || c === 86
        ? 'Снег'
        : c >= 51
          ? 'Дождь'
          : c >= 45
            ? 'Туман'
            : c > 1
              ? 'Облачно'
              : 'Ясно'
  last = { time: Date.now(), temp: Math.round(t), night: !is_day, type }
  return last
}

// Warm the forecast while the player is still at home. Only the first
// request can delay entry. A failed refresh keeps the last usable sky.
export function useWeather(enabled) {
  const [sky, setSky] = useState(() => (last && Date.now() - last.time < lifetime ? last : null))
  useEffect(() => {
    if (!enabled) return
    let live = true,
      controller,
      next
    async function refresh() {
      controller = new AbortController()
      const timer = setTimeout(() => controller.abort(), 3500)
      try {
        const data = await forecast(controller.signal)
        if (live) {
          setSky(data)
          next = setTimeout(refresh, Math.max(1000, lifetime - (Date.now() - data.time)))
        }
      } catch {
        if (live) {
          setSky((current) => current ?? false)
          next = setTimeout(refresh, 60000)
        }
      } finally {
        clearTimeout(timer)
      }
    }
    refresh()
    return () => {
      live = false
      controller.abort()
      clearTimeout(next)
    }
  }, [enabled])
  return sky
}
