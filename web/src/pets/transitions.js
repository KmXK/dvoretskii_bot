import { MathUtils } from 'three'

const { lerp, smoothstep } = MathUtils
export const viewDuration = 0.42

export function samePet(a, b) {
  return ['kind', 'coat', 'ears', 'bow'].every((key) => a?.[key] === b?.[key])
}

export function inRoom(mode) {
  return ['home', 'edit', 'studio', 'meal'].includes(mode)
}

export function interpolateView(from, to, elapsed) {
  const u = smoothstep(elapsed, 0, viewDuration)
  return {
    height: lerp(from.height, to.height, u),
    floor: lerp(from.floor, to.floor, u),
    elevation: lerp(from.elevation, to.elevation, u),
  }
}

// A different room or model needs a new scene. Retain just the last rendered
// frame until the replacement has been drawn, including the old CSS backdrop.
export function sceneFade(canvas) {
  let cleanup
  function cancel() {
    cleanup?.()
    cleanup = null
  }
  function capture(background) {
    cancel()
    const still = document.createElement('canvas')
    still.width = canvas.width
    still.height = canvas.height
    still.getContext('2d').drawImage(canvas, 0, 0)
    still.style.background = 'url(' + background + ') center top/cover'
    still.style.pointerEvents = 'none'
    still.setAttribute('aria-hidden', 'true')
    canvas.after(still)
    const fade = still.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 260, easing: 'ease-in-out' })
    cleanup = () => {
      fade.onfinish = null
      fade.cancel()
      still.remove()
      still.width = still.height = 0
    }
    fade.onfinish = cancel
  }
  return { capture, cancel }
}

// Departure can be requested while the door is still swinging shut.
// On a failed request, return along the same path instead of teleporting.
export function carrierMotion(reduced) {
  let age = reduced ? 1.5 : 0,
    travel = 0
  return (dt, leaving) => {
    const movingTime = Math.max(0, age + dt - 1.5)
    age = Math.min(1.5, age + dt)
    if (reduced) travel = leaving ? 1 : 0
    else if (!leaving) travel = Math.max(0, travel - dt / 0.5)
    else travel = Math.min(1, travel + movingTime / 1.04)
    return {
      closed: smoothstep(age, 0.28, 1.23),
      latched: smoothstep(age, 1.23, 1.5),
      travel: smoothstep(travel, 0, 1),
    }
  }
}
