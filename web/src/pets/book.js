import * as T from 'three'
import { block, part, paw } from './props'
import { coverPrint, pagePrint } from './albumPrints'
import { leaf, bend } from './leaf.js'

const { clamp, smoothstep } = T.MathUtils
const pi = Math.PI

function board(parent, side) {
  const half = new T.Group()
  parent.add(half)
  block(half, 0xa64039, side * 0.535, 0, -0.154, 1.09, 2.54, 0.083, 0.04)
  for (let i = 0; i < 5; i++) {
    block(
      half,
      i % 2 ? 0xe7bd87 : 0xffe6ba,
      side * 0.508,
      0,
      -0.11 + 0.014 * i,
      1.042 - i * 0.009,
      2.468 - i * 0.015,
      0.016,
      0.008,
    )
  }
  for (const y of [-1.208, 1.208]) {
    block(half, 0xf5b857, side * 1.014, y, -0.156, 0.132, 0.13, 0.09)
  }
  return half
}

function binding(parent) {
  const front = board(parent, -1)
  const back = board(parent, 1)
  block(back, 0x793231, 0, 0, -0.12, 0.15, 2.54, 0.15, 0.071)
  const outside = new T.Group()
  front.add(outside)
  outside.rotation.y = pi
  outside.position.z = -0.197
  const cover = part(outside, new T.PlaneGeometry(1.05, 2.49), 0xffffff, 0.535, 0, 0)
  cover.material.map = coverPrint()
  const medal = part(outside, new T.CylinderGeometry(0.24, 0.25, 0.038, 48), 0xffc15d, 0.56, 0.1, 0.016)
  medal.rotation.x = pi / 2
  part(outside, new T.CircleGeometry(0.22, 48), 0xffe8be, 0.56, 0.1, 0.036)
  paw(outside, 0xd35843, 0.56, 0.096, 0.049, 0.165)
  // Cloth bookmark projecting from the lower edge.
  block(back, 0x419589, 0.73, -1.23, -0.102, 0.134, 0.294, 0.017)
  return { front, back }
}

export function book(canvas, home, stage, initial, changed, fadeOut) {
  const renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true })
  const width = Math.min(1152, Math.ceil(canvas.clientWidth * Math.max(2, devicePixelRatio)))
  renderer.setSize(width, Math.round(width * 1.24), false)
  const world = new T.Scene()
  const camera = new T.PerspectiveCamera(29, 1 / 1.24, 0.1, 20)
  camera.position.z = 5.86
  const sun = new T.DirectionalLight(0xfff5e8, 2.05)
  sun.position.set(-4, 6, 6)
  world.add(sun, new T.HemisphereLight(0xfffbef, 0xffd9c9, 2))
  const volume = new T.Group()
  world.add(volume)
  const { front, back } = binding(volume)
  const left = leaf(front, T.BackSide),
    right = leaf(back, T.FrontSide)
  const curl = leaf(volume, T.FrontSide),
    reverse = leaf(volume, T.BackSide, curl.geometry)
  const pages = new Map(),
    queue = []
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
  let current = initial,
    turn,
    pending,
    drag,
    frame,
    last,
    age = 0,
    closing,
    opened = reduced ? 1 : 0
  function texture(spread, verso) {
    const key = spread * 2 + Number(verso)
    if (!pages.has(key)) pages.set(key, pagePrint(spread, verso, home, queue, stage))
    return pages.get(key)
  }
  function schedule() {
    frame ??= requestAnimationFrame(draw)
  }
  function draw(time) {
    frame = null
    const dt = Math.min(0.1, (time - (last ?? time)) / 1000)
    last = time
    if (closing && !turn) {
      closing.age += dt
      opened = closing.from * (1 - smoothstep(closing.age, 0, 0.52))
      fadeOut(smoothstep(closing.age, 0.45, 0.65))
      if (closing.age >= 0.65) return closing.done()
      schedule()
    } else if (opened < 1) {
      age += dt
      opened = smoothstep(age, 0.21, 1.12)
      schedule()
    }
    if (turn) {
      if (drag) turn.value += (turn.goal - turn.value) * (1 - Math.exp(-dt * 32))
      else {
        turn.elapsed = turn.elapsed == null ? 0 : turn.elapsed + dt
        turn.from ??= turn.value
        const duration = closing ? 0.15 : 0.16 + 0.34 * Math.abs(turn.goal - turn.from)
        turn.value = T.MathUtils.lerp(turn.from, turn.goal, smoothstep(turn.elapsed, 0, duration))
      }
      if (Math.abs(turn.goal - turn.value) > 0.003) schedule()
      else if (!drag) {
        if (turn.goal) {
          current = turn.page
          changed(current)
        }
        turn = null
        if (closing) schedule()
        else if (pending != null) {
          const page = pending
          pending = null
          go(page)
        }
      }
    }
    const closed = 1 - opened
    camera.position.z = 5.86 + 0.62 * Math.sin(pi * opened)
    volume.position.x = -0.525 * closed
    volume.rotation.set(-0.259 + 0.06 * closed, 0.27 * closed, 0.045 * closed)
    front.rotation.y = pi * closed
    const backwards = turn?.page < current
    // At either end the moving page rests exactly on the stationary one.
    left.visible = !turn || (backwards ? turn.value > 0 : turn.value < 1)
    right.visible = !turn || (backwards ? turn.value < 1 : turn.value > 0)
    const amount = turn ? (backwards ? 1 - turn.value : turn.value) : 0
    left.material.map = texture(backwards ? turn.page : current, true)
    right.material.map = texture(turn && !backwards ? turn.page : current, false)
    camera.position.z += 0.24 * Math.sin(pi * amount)
    const shade = Math.sin(amount * pi) * 0.45
    bend(left, 1, 0, shade * amount)
    bend(right, 0, 0, shade * (1 - amount) + 0.62 * closed)
    curl.visible = reverse.visible = !!turn
    if (turn) {
      curl.material.map = texture(backwards ? turn.page : current, false)
      reverse.material.map = texture(backwards ? current : turn.page, true)
      bend(curl, amount, turn.corner)
    }
    if (!closing && queue.length && (opened === 0 || opened === 1)) {
      queue.shift()()
      schedule()
    }
    renderer.render(world, camera)
  }
  function go(page) {
    if (page < 0 || page > 8 || drag || closing) return
    if (turn) {
      pending = page
      return
    }
    if (page === current) return
    if (reduced || opened < 1) {
      current = page
      changed(page)
    } else turn = { page, value: 0, corner: -0.58, goal: 1 }
    schedule()
  }
  canvas.onpointerdown = (e) => {
    if (turn || drag || closing || opened < 1 || e.button !== 0) return
    const rect = canvas.getBoundingClientRect()
    canvas.setPointerCapture(e.pointerId)
    drag = {
      id: e.pointerId,
      x: e.clientX,
      corner: 1 - (2 * (e.clientY - rect.top)) / rect.height,
      width: rect.width,
    }
  }
  canvas.onpointermove = (e) => {
    if (drag?.id !== e.pointerId) return
    const delta = (drag.x - e.clientX) / drag.width
    if (!turn && Math.abs(delta) > 0.018) {
      const page = current + Math.sign(delta)
      if (page < 0 || page > 8) return
      turn = { page, value: 0, corner: drag.corner, goal: 0 }
    }
    if (!turn) return
    turn.goal = clamp(delta * Math.sign(turn.page - current) * 1.42, 0, 1)
    if (!reduced) schedule()
  }
  canvas.onpointerup =
    canvas.onlostpointercapture =
    canvas.onpointercancel =
      (e) => {
        if (drag?.id !== e.pointerId) return
        drag = null
        if (!turn) return
        turn.goal = e.type === 'pointerup' && turn.goal > 0.26 ? 1 : 0
        if (reduced) {
          const page = turn.goal ? turn.page : current
          turn = null
          go(page)
        }
        schedule()
      }
  schedule()
  return {
    go,
    step(direction) {
      go((pending ?? (turn?.goal ? turn.page : current)) + direction)
    },
    close(done) {
      if (closing) return
      if (reduced || !opened) return done()
      drag = pending = null
      if (turn) {
        turn.goal = turn.value >= 0.5 ? 1 : 0
        turn.from = turn.value
        turn.elapsed = 0
      }
      last = null
      closing = { done, from: opened, age: 0 }
      schedule()
    },
    destroy() {
      cancelAnimationFrame(frame)
      canvas.onpointerdown =
        canvas.onpointermove =
        canvas.onpointerup =
        canvas.onlostpointercapture =
        canvas.onpointercancel =
          null
      const textures = new Set(pages.values())
      world.traverse((obj) => {
        obj.geometry?.dispose()
        if (obj.material?.map) textures.add(obj.material.map)
        obj.material?.dispose()
      })
      for (const texture of textures) texture.dispose()
      renderer.dispose()
    },
  }
}
