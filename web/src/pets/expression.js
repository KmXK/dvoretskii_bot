import { MathUtils } from 'three'

// Keep the lids together for several frames even on a slow phone. The
// kitten takes longer to open its eyes after a relaxed slow blink.
export function eyelids(t, kind) {
  const cat = kind === 2
  const period = cat ? 6.7 : kind === 1 ? 5.3 : 6.1
  const cycle = Math.floor(t / period)
  const time = t - cycle * period
  const drift = 0.26 * Math.sin(cycle * 2.4 + kind)
  function blink(start, close, hold, open) {
    const age = time - start
    return (
      MathUtils.smoothstep(age, 0, close) * (1 - MathUtils.smoothstep(age, close + hold, close + hold + open))
    )
  }
  return Math.max(
    blink(0.94 + drift, cat ? 0.18 : 0.097, cat ? 0.19 : 0.12, cat ? 0.32 : 0.158),
    blink(period * 0.69 - drift, 0.086, 0.109, 0.166),
    cycle % 3 === 1 ? blink(period * 0.69 - drift + 0.46, 0.075, 0.088, 0.139) : 0,
  )
}
