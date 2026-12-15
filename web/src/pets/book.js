import * as T from 'three'
import { coats, grades, rarity } from './fur'

const columns = 44,
  rows = 16
function printPage(page, home, stage, queue, redraw) {
  const sheet = document.createElement('canvas')
  sheet.width = 720
  sheet.height = 972
  const ctx = sheet.getContext('2d')
  const texture = new T.CanvasTexture(sheet)
  texture.colorSpace = T.SRGBColorSpace
  const paper = ctx.createLinearGradient(0, 0, 720, 0)
  paper.addColorStop(0, '#e1bd8f')
  paper.addColorStop(0.09, '#fff3da')
  paper.addColorStop(0.96, '#fff6dc')
  paper.addColorStop(1, '#f8deb4')
  ctx.fillStyle = paper
  ctx.fillRect(0, 0, 720, 972)
  ctx.textAlign = 'center'
  for (let i = 0; i < 6; i++) {
    const coat = (page % 3) * 6 + i
    const pet = home.seen.find((p) => p.kind === Math.floor(page / 3) && p.coat === coat)
    const grade = rarity(home.tiers, coat)
    function card(image) {
      ctx.save()
      ctx.translate(213 + (i % 2) * 323, 169 + Math.floor(i / 2) * 315)
      ctx.rotate(i % 2 ? 0.044 : -0.044)
      ctx.shadowColor = '#572a1855'
      ctx.shadowOffsetY = 6
      ctx.shadowBlur = 10
      ctx.fillStyle = '#fffef9'
      ctx.fillRect(-148, -141, 296, 282)
      ctx.shadowColor = 'transparent'
      const bg = ctx.createRadialGradient(0, -35, 12, 0, -35, 176)
      bg.addColorStop(0, '#fff6db')
      bg.addColorStop(1, '#edc28f')
      ctx.fillStyle = bg
      ctx.fillRect(-138, -131, 276, 197)
      if (image) ctx.drawImage(image, -99, -131, 197, 197)
      else if (!pet) {
        ctx.fillStyle = '#b98151'
        ctx.font = '900 82px "Nunito Variable", sans-serif'
        ctx.fillText('?', 0, -3)
      }
      ctx.fillStyle = '#694432'
      ctx.font = '900 28px "Nunito Variable", sans-serif'
      ctx.fillText(coats[coat][0], 0, 99, 277)
      ctx.fillStyle = ['#986b48', '#338479', '#8757b1', '#c04a70'][grades.indexOf(grade)]
      ctx.font = '800 23px "Nunito Variable", sans-serif'
      ctx.fillText(grade, 0, 126)
      ctx.rotate(-0.061)
      ctx.fillStyle = i % 3 === 2 ? '#8ecabc99' : '#f4bd869e'
      ctx.fillRect(-54, -151, 108, 27)
      ctx.restore()
    }
    card()
    if (pet) {
      const img = new Image()
      img.onload = () => {
        card(img)
        texture.needsUpdate = true
        redraw()
      }
      queue.push(() => {
        img.src = stage.portrait(pet)
      })
    }
  }
  return texture
}

export function book(canvas, home, stage, initial, changed) {
  const renderer = new T.WebGLRenderer({ canvas, antialias: true })
  renderer.setSize(720, 972, false)
  const world = new T.Scene()
  const camera = new T.OrthographicCamera(0, 1, 1, 0, 0.01, 6)
  camera.position.z = 3
  const pages = new Map()
  const queue = []
  const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
  let current = initial,
    turn,
    drag,
    frame,
    last = 0,
    disposed = false
  function texture(page) {
    if (!pages.has(page)) pages.set(page, printPage(page, home, stage, queue, schedule))
    return pages.get(page)
  }
  function leaf() {
    const geo = new T.PlaneGeometry(1, 1, columns, rows)
    geo.translate(0.5, 0.5, 0)
    geo.setAttribute(
      'color',
      new T.Float32BufferAttribute(new Float32Array(geo.attributes.position.count * 3).fill(1), 3),
    )
    const mesh = new T.Mesh(geo, new T.MeshBasicMaterial({ vertexColors: true, side: T.DoubleSide }))
    mesh.frustumCulled = false
    world.add(mesh)
    return mesh
  }
  const flat = leaf(),
    curl = leaf()
  curl.material.side = T.FrontSide
  const reverse = new T.Mesh(
    curl.geometry,
    new T.MeshBasicMaterial({ side: T.BackSide, color: 0xffe6be, vertexColors: true }),
  )
  reverse.frustumCulled = false
  world.add(reverse)
  function schedule() {
    if (!disposed && !frame) frame = requestAnimationFrame(draw)
  }
  // Integrate the tangent of each strip. Arc length is fixed, even when
  // pulling a corner faster than the opposite edge can follow.
  function bend(amount, corner) {
    const { position, color } = curl.geometry.attributes
    const shade = flat.geometry.attributes.color
    for (let j = 0; j <= rows; j++) {
      let x = 0,
        z = 0.002
      const f = amount + corner * (0.5 - j / rows) * Math.sin(Math.PI * amount) * 0.29
      for (let i = 0; i <= columns; i++) {
        const k = j * (columns + 1) + i
        const u = i / columns
        const angle = Math.max(0, f * 1.72 + (u - 0.5) * 1.59 * Math.sin(f * Math.PI))
        const light = 0.84 + 0.16 * Math.cos(angle * 2) + 0.18 * Math.sin(angle * 3)
        color.setXYZ(k, light, light, light)
        position.setXYZ(k, x, 1 - j / rows, z)
        x += Math.cos(angle) / columns
        z += Math.sin(angle) / columns
      }
      for (let i = 0; i <= columns; i++) {
        const distance = i / columns - x
        const light = 1 - 0.56 * Math.sin(f * Math.PI) * Math.exp(-Math.max(0, distance) * 9)
        shade.setXYZ(j * (columns + 1) + i, light, light, light)
      }
    }
    position.needsUpdate = color.needsUpdate = shade.needsUpdate = true
  }
  function draw(time) {
    frame = null
    if (turn) {
      // Damped torsion spring. Substeps keep the leaf stable on slow phones.
      let dt = Math.min(0.05, (time - last) / 1000)
      while (dt > 0) {
        const step = Math.min(dt, 1 / 120)
        const rate = drag ? 34 : 15
        turn.velocity += ((turn.goal - turn.value) * rate * rate - 1.77 * rate * turn.velocity) * step
        turn.value += turn.velocity * step
        dt -= step
      }
      if (Math.abs(turn.value - turn.goal) < 0.002 && Math.abs(turn.velocity) < 0.06) {
        if (!drag) {
          if (turn.goal === 1) {
            current = turn.page
            changed(current)
          }
          turn = null
          bend(0, 0)
        }
      } else schedule()
    }
    last = time
    const back = turn?.page < current
    flat.material.map = texture(turn && !back ? turn.page : current)
    curl.visible = reverse.visible = !!turn
    if (turn) {
      curl.material.map = texture(back ? turn.page : current)
      const progress = T.MathUtils.clamp(turn.value, 0, 1)
      bend(back ? 1 - progress : progress, turn.corner)
    }
    renderer.render(world, camera)
    if (!turn && queue.length) {
      queue.shift()()
      if (queue.length) schedule()
    }
  }
  function go(page) {
    if (page < 0 || page > 8 || page === current || drag) return
    if (reduced) {
      current = page
      changed(page)
    } else if (!turn) turn = { page, value: 0, velocity: 0, corner: -0.58, goal: 1 }
    schedule()
  }
  canvas.onpointerdown = (e) => {
    if (turn || drag || e.button !== 0) return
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
      turn = { page, value: 0, velocity: 0, corner: drag.corner, goal: 0 }
    }
    if (!turn) return
    turn.goal = T.MathUtils.clamp(delta * Math.sign(turn.page - current) * 1.3, 0, 1)
    if (!reduced) schedule()
  }
  canvas.onpointerup =
    canvas.onlostpointercapture =
    canvas.onpointercancel =
      (e) => {
        if (drag?.id !== e.pointerId) return
        drag = null
        if (!turn) return
        turn.goal =
          e.type === 'pointerup' && (turn.goal > 0.34 || (turn.goal > 0.09 && turn.velocity > 1.3)) ? 1 : 0
        if (reduced) {
          if (turn.goal) {
            current = turn.page
            changed(current)
          }
          turn = null
        }
        schedule()
      }
  schedule()
  return {
    go,
    destroy() {
      disposed = true
      cancelAnimationFrame(frame)
      canvas.onpointerdown =
        canvas.onpointermove =
        canvas.onpointerup =
        canvas.onlostpointercapture =
        canvas.onpointercancel =
          null
      for (const page of pages.values()) page.dispose()
      for (const mesh of [flat, curl]) {
        mesh.geometry.dispose()
        mesh.material.dispose()
      }
      reverse.material.dispose()
      renderer.dispose()
    },
  }
}
