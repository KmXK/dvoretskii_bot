import * as T from 'three'
import { careTools, leaves } from './care'
import { createPet, dispose, rug, toy } from './model'
import { garden, tilt } from './garden'
import homeImage from './home.webp'
import mint from './mint.webp'
import moon from './moon.webp'
import yardImage from './yard.webp'

export const backgrounds = [homeImage, mint, moon, yardImage]

function sound() {
  let context,
    buffer,
    last = 0
  function play(kind) {
    if (!window.AudioContext) return
    context ??= new AudioContext()
    const t = context.currentTime
    if (t - last < 0.095 && kind !== 'happy') return
    last = t
    const chime = kind === 'happy' || kind === 'foam'
    const gain = context.createGain()
    gain.connect(context.destination)
    gain.gain.setValueAtTime(0.0001, t)
    gain.gain.exponentialRampToValueAtTime(chime ? 0.05 : 0.135, t + 0.028)
    gain.gain.exponentialRampToValueAtTime(0.0001, t + (kind === 'happy' ? 0.55 : 0.21))
    let source
    if (chime) {
      source = context.createOscillator()
      source.frequency.setValueAtTime(kind === 'happy' ? 659 : 540, t)
      source.frequency.setValueAtTime(kind === 'happy' ? 988 : 770, t + 0.08)
      source.connect(gain)
    } else {
      buffer ??= context.createBuffer(1, context.sampleRate, context.sampleRate)
      if (!buffer.getChannelData(0)[0]) {
        const samples = buffer.getChannelData(0)
        for (let i = 0; i < samples.length; i++)
          samples[i] = (Math.random() * 2 - 1) * (0.74 + 0.26 * Math.cos(i * 0.003))
      }
      source = context.createBufferSource()
      source.buffer = buffer
      const filter = context.createBiquadFilter()
      filter.type = 'bandpass'
      filter.frequency.value = kind === 'hand' ? 125 : kind === 'brush' ? 3200 : 1350
      source.connect(filter).connect(gain)
    }
    source.start(t)
    source.stop(t + 0.6)
  }
  return { play, dispose: () => context?.close() }
}

export function scene(canvas, callbacks) {
  const renderer = new T.WebGLRenderer({ canvas, alpha: true, antialias: true })
  const camera = new T.OrthographicCamera(-2, 2, 3, -3, 0.1, 80)
  const world = new T.Scene()
  world.add(new T.HemisphereLight(0xfffaf1, 0xffd5bd, 1.95))
  const sun = new T.DirectionalLight(0xfff2dc, 2.1)
  sun.position.set(-4, 7, 5)
  world.add(sun)
  const music = sound(),
    ray = new T.Raycaster(),
    mouse = new T.Vector2()
  const images = backgrounds.map((url) => {
    const img = new Image()
    img.src = url
    return img
  })
  let frame,
    lastSpark = 0,
    lastFrame = 0,
    angle = -0.2,
    target = -0.2,
    width,
    height,
    group,
    animals = [],
    item
  let config = {},
    pointer,
    last,
    love = 0,
    secret = 0,
    jump = 0,
    progress,
    hint,
    yardMotion,
    tools,
    debris
  const now = () => performance.now() / 1000
  function resize() {
    const w = canvas.clientWidth,
      h = canvas.clientHeight
    if (!w || !h) return
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.85, 1500 / Math.max(w, h)))
    renderer.setSize(w, h, false)
    const editor = config.mode === 'edit',
      studio = config.mode === 'studio',
      yard = config.mode === 'yard'
    const tall = config.pet?.kind === 0 && config.pet.ears === 1
    height = Math.max(
      editor ? (tall ? 10.3 : 8.2) : yard ? 9.2 : tall ? 7.34 : 5.86,
      ((yard ? 7.6 : 3.14) * h) / w,
    )
    width = (height * w) / h
    const floor = editor ? 0.464 : yard ? 0.634 : studio ? 0.611 : 0.665
    Object.assign(camera, {
      left: -width / 2,
      right: width / 2,
      top: height * floor,
      bottom: -height * (1 - floor),
    })
    camera.position.set(0, yard ? (16 * tilt) / Math.sqrt(1 - tilt * tilt) : 3.4, 16)
    camera.lookAt(0, 0, 0)
    camera.updateProjectionMatrix()
    if (yardMotion) yardMotion.resize(width, height)
  }
  const observer = new ResizeObserver(resize)
  observer.observe(canvas)
  function setup(next) {
    config = next
    if (group) dispose(group)
    yardMotion = null
    animals = []
    group = new T.Group()
    world.add(group)
    resize()
    const { mode, pets, pet, rugId, toyId } = config
    const evening = config.room === 2
    sun.color.set(evening ? 0xffbe80 : 0xfff2dc)
    sun.position.x = evening ? -8 : -4
    const yard = mode === 'yard',
      dirty = mode === 'care' || mode === 'album' || mode === 'invitation'
    if (!yard) rug(group, rugId)
    item = toy(group, yard ? 1 : toyId)
    animals = (yard ? pets : [pet]).map((p, i) => {
      const animal = createPet(group, p, dirty, yard)
      animal.slot = i
      return animal
    })
    if (yard) {
      yardMotion = garden(animals, item)
      yardMotion.resize(width, height)
    }
    if (evening)
      group.traverse((m) => {
        if (m.material?.uniforms?.dirt) m.material.uniforms.warm.value = 1
      })
    debris = dirty ? leaves(animals[0].parts) : null
    tools = mode === 'care' ? careTools(group, camera) : null
    progress = {
      total: animals[0].parts.reduce((sum, m) => sum + (m.userData.mask?.total ?? 0), 0),
      cleaned: 0,
      washed: false,
      brushed: 0,
      secret: false,
      finished: false,
      strokes: [0, 0, 0, 0],
    }
    if (mode === 'album' || mode === 'invitation')
      for (const m of animals[0].parts) m.userData.mask.reset(false)
    pointer = null
    angle = target = -0.115
    love = jump = secret = 0
    hint = false
    if (mode === 'album') jump = now() + 0.625
    draw(now())
  }
  function draw(t, dt = 0) {
    if (!animals.length) return
    if (yardMotion) {
      yardMotion.update(dt)
    } else {
      angle += T.MathUtils.clamp((target - angle) * (1 - Math.exp(-dt * 12)), -dt * 5.2, dt * 5.2)
      const animal = animals[0]
      if (tools) for (const m of animal.parts) m.userData.mask.fade(dt)
      animal.root.rotation.y = angle
      const side = Math.abs(Math.sin(angle))
      const footprint = [3.26, 3.21, 3.55][config.pet.kind]
      animal.root.scale.setScalar(Math.min(1, width / (2.78 + (footprint - 2.78) * side)))
      animal.animate(
        t,
        T.MathUtils.clamp((love - t) * 3, 0, 1),
        T.MathUtils.clamp((secret - t) * 2, 0, 1),
        0,
        Math.sin(Math.PI * T.MathUtils.clamp((jump - t) * 1.6, 0, 1)),
        dt,
      )
    }
    renderer.render(world, camera)
  }
  function loop(ms) {
    frame = requestAnimationFrame(loop)
    if (document.hidden) return
    const dt = Math.min(0.06, (ms - lastFrame) / 1000)
    lastFrame = ms
    draw(ms / 1000, dt)
  }
  loop(0)
  function hit(x, y) {
    mouse.set(x * 2 - 1, 1 - y * 2)
    ray.setFromCamera(mouse, camera)
    return ray.intersectObjects(
      animals.flatMap((a) => a.parts),
      false,
    )[0]
  }
  function clean(hit, kind, point, t) {
    const p = progress
    if (p.finished) return
    const { part } = hit.object.userData
    const radius = kind === 'foam' ? 0.416 : kind === 'brush' ? 0.291 : 0.314
    const stroke = () => {
      debris.sweep(hit.point, radius)
      let polished = false
      for (const m of animals[0].parts) {
        const local = m.worldToLocal(hit.point.clone())
        const result = m.userData.mask.stroke(local, radius, kind)
        if (kind === 'brush') polished ||= result > 0
        else p.cleaned += result
      }
      return polished
    }
    const isSweet = part === ['ear', 'body', 'head'][config.pet.kind]
    if (kind === 'hand') {
      if (isSweet && ++p.strokes[3] >= 4 && !p.secret) {
        p.secret = true
        celebrate()
        callbacks.tip([config.name + ' нежится', 'Дай лапу!', 'Мур-р-р…'][config.pet.kind] + '  ♥')
      }
    } else if (!p.washed && (kind === 'sponge' || kind === 'foam')) {
      p.strokes[kind === 'foam' ? 1 : 0]++
      stroke()
      if (p.cleaned >= p.total * 0.79 && p.strokes[0] + p.strokes[1] >= 8) {
        for (const m of animals[0].parts) m.userData.mask.rinse()
        debris.show(false)
        p.washed = true
        hint = false
        callbacks.tool('brush')
        callbacks.tip('Осталось расчесать шерстку')
      } else if (!hint && p.cleaned / p.total > 0.39) {
        hint = true
        callbacks.tip('Проведи по коврику, чтобы повернуть')
      }
    } else if (kind === 'brush') {
      if (!stroke()) {
        if (!p.washed && !hint) {
          callbacks.tip('Сначала смой грязь на этом месте')
          hint = true
        }
        return
      }
      p.strokes[2]++
      p.brushed = Math.min(p.washed ? 56 : 42, p.brushed + 1)
      if (p.washed && p.brushed === 56) {
        p.finished = true
        tools.hide()
        celebrate()
        target = Math.round(angle / (Math.PI * 2)) * Math.PI * 2 - 0.115
        callbacks.done(p.strokes)
      }
    }
    callbacks.change({
      washed: p.washed,
      percent: Math.min(100, Math.floor(100 * (p.washed ? p.brushed / 56 : p.cleaned / (0.79 * p.total)))),
      secret: p.secret,
    })
    effect(kind, point, t)
  }
  function celebrate() {
    const t = now()
    secret = love = t + 2
    jump = t + 0.625
    if (config.sound) music.play('happy')
    if (config.sound) navigator.vibrate?.(16)
  }
  function effect(kind, point, t) {
    if (kind === 'hand' || kind === 'brush') love = t + 0.6
    if (config.sound) music.play(kind)
    if (t - lastSpark > 0.077) {
      if (kind === 'brush')
        for (let i = 0; i < 2; i++) {
          callbacks.spark(kind, {
            x: point.x + Math.random() * 79 - 39,
            y: point.y + Math.random() * 54 - 25,
          })
        }
      callbacks.spark(kind, point)
      lastSpark = t
    }
  }
  function move(e) {
    if (e.pointerId !== pointer) return
    const rect = canvas.getBoundingClientRect()
    const point = { x: e.clientX - rect.x, y: e.clientY - rect.y }
    const x = point.x / rect.width,
      y = point.y / rect.height
    const first = !last,
      t = now()
    if (!first && Math.hypot(point.x - last.x, point.y - last.y) < 5) return
    const h = hit(x, y)
    if (first) config.rotating = !h && config.mode !== 'yard'
    if (tools && !config.rotating && !progress.finished) {
      tools.place(h, config.tool, first ? 0 : point.x - last.x, first ? 0 : point.y - last.y)
      callbacks.cursor(config.tool === 'hand' ? point : null)
    }
    if (config.mode === 'yard') {
      if (first) {
        if (h) {
          const animal = animals.find((a) => a.parts.includes(h.object))
          callbacks.choose(animal.slot)
        } else {
          yardMotion.toss(x, y)
          if (config.sound) music.play('foam')
        }
      }
    } else if (config.rotating) {
      if (last) target += (point.x - last.x) * 0.014
    } else if (h) {
      if (config.mode === 'care') clean(h, config.tool, point, t)
      else {
        effect('hand', point, t)
        if (h.object.userData.part === ['ear', 'body', 'head'][config.pet.kind]) secret = t + 1.3
      }
    }
    last = point
  }
  function down(e) {
    if (pointer != null || !animals.length) return
    pointer = e.pointerId
    last = null
    canvas.setPointerCapture(pointer)
    move(e)
  }
  function up(e) {
    if (pointer === e.pointerId) {
      pointer = null
      tools?.hide()
      callbacks.cursor(null)
    }
  }
  canvas.onpointerdown = down
  canvas.onpointermove = move
  canvas.onpointerup = canvas.onpointercancel = canvas.onlostpointercapture = up

  // Composite WebGL over the exact same crop used for the room.
  async function photo(pair = false) {
    tools?.hide()
    const original = group
    const img = images[config.room]
    await img.decode()
    if (original !== group) throw Error('Сцена изменилась')
    const out = document.createElement('canvas'),
      ctx = out.getContext('2d')
    const w = Math.min(pair ? 640 : 960, Math.floor((1420 * canvas.width) / canvas.height))
    const h = Math.round((w * canvas.height) / canvas.width)
    out.width = w * (pair ? 2 : 1)
    out.height = h
    const scale = Math.max(w / img.width, h / img.height)
    for (let i = 0; i < (pair ? 2 : 1); i++) {
      ctx.save()
      ctx.translate(i * w, 0)
      ctx.beginPath()
      ctx.rect(0, 0, w, h)
      ctx.clip()
      ctx.drawImage(img, (w - img.width * scale) * 0.5, 0, img.width * scale, img.height * scale)
      if (pair) debris?.show(!i)
      if (pair) for (const m of animals[0].parts) m.userData.mask.reset(!i)
      draw(now())
      ctx.drawImage(canvas, 0, 0, w, h)
      if (pair) {
        ctx.fillStyle = '#fffaee'
        ctx.beginPath()
        ctx.roundRect(24, 28, 190, 72, 36)
        ctx.fill()
        ctx.fillStyle = '#704130'
        ctx.font = '900 38px "Nunito Variable", sans-serif'
        ctx.textAlign = 'center'
        ctx.fillText(i ? 'После' : 'До', 119, 77)
      }
      ctx.restore()
    }
    return out.toDataURL('image/jpeg', 0.91)
  }
  return {
    setup,
    photo,
    turn: () => {
      target += Math.PI * 0.67
    },
    update: (changes) => Object.assign(config, changes),
    destroy() {
      cancelAnimationFrame(frame)
      observer.disconnect()
      music.dispose()
      if (group) dispose(group)
      renderer.dispose()
      canvas.onpointerdown =
        canvas.onpointermove =
        canvas.onpointerup =
        canvas.onpointercancel =
        canvas.onlostpointercapture =
          null
    },
  }
}
