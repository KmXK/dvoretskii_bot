import * as T from 'three'
import { createPet, dispose, rug, toy } from './model'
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
    food
  const project = (p) => new T.Vector3((p.x - 0.5) * width, 0, (p.y - 0.61) * height * 2.7)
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
      editor ? (tall ? 10.3 : 8.2) : yard ? 6.6 : tall ? 7.34 : 5.86,
      ((yard ? 5.6 : 3.52) * h) / w,
    )
    width = (height * w) / h
    const floor = editor ? 0.464 : yard ? 0.61 : studio ? 0.611 : 0.665
    Object.assign(camera, {
      left: -width / 2,
      right: width / 2,
      top: height * floor,
      bottom: -height * (1 - floor),
    })
    camera.position.set(0, yard ? 7.3 : 5.5, 16)
    camera.lookAt(0, 0, 0)
    camera.updateProjectionMatrix()
  }
  const observer = new ResizeObserver(resize)
  observer.observe(canvas)
  function setup(next) {
    config = next
    if (group) dispose(group)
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
    if (yard) item.position.set(1.37, 0.22, 0.86)
    food = null
    animals = (yard ? pets : [pet]).map((p, i) => {
      const animal = createPet(group, p, dirty, yard)
      animal.slot = i
      if (yard) {
        animal.root.scale.setScalar(Math.min(0.845, 1.22 / Math.sqrt(pets.length)))
        animal.phase = (i * 2 * Math.PI) / pets.length
      }
      return animal
    })
    if (evening)
      group.traverse((m) => {
        if (m.material?.uniforms?.dirt) m.material.uniforms.warm.value = 1
      })
    progress = {
      total: animals[0].parts.reduce((sum, m) => sum + m.userData.mask.cells.length, 0),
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
    angle = target = -0.19
    love = jump = secret = 0
    hint = false
    if (mode === 'album') jump = now() + 0.625
    draw(now())
  }
  function draw(t) {
    if (!animals.length) return
    const yard = config.mode === 'yard'
    angle += (target - angle) * 0.18
    animals.forEach(({ root, animate, phase }, i) => {
      const walking = t * 1.1 + i * 3
      if (yard) {
        const a = phase + t * 0.38
        const reach = food ? Math.max(0, Math.min(1, (t - food.t) * 1.6, (5 - t + food.t) * 0.56)) : 0
        const x = width * 0.286 * Math.cos(a),
          z = height * 0.315 * Math.sin(a)
        const destX = food ? food.x + Math.cos(phase) * Math.min(1.34, 0.62 + animals.length * 0.13) : 0
        const destZ = food ? food.z + Math.sin(phase) * Math.min(1.9, 0.65 + animals.length * 0.19) : 0
        root.position.x = T.MathUtils.lerp(x, destX, reach)
        root.position.z = T.MathUtils.lerp(z, destZ, reach)
        const facing =
          reach > 0.35
            ? Math.atan2(food.x - root.position.x, food.z - root.position.z)
            : -0.97 * Math.sin(a) + 0.21 * Math.sin(walking)
        const delta = facing - root.rotation.y
        root.rotation.y += 0.21 * Math.atan2(Math.sin(delta), Math.cos(delta))
      } else root.rotation.y = angle
      animate(
        t + i * 29,
        Math.min(1, Math.max(0, (love - t) * 3)),
        Math.min(1, Math.max(0, (secret - t) * 2)),
        yard ? Math.sin(9 * t + i) : 0,
        Math.sin(Math.PI * T.MathUtils.clamp((jump - t) * 1.6, 0, 1)),
      )
    })
    if (yard && food) {
      const k = Math.min(1, (t - food.t) * 2)
      item.position.lerpVectors(food.from, food, k)
      item.position.y = 0.24 + 0.69 * Math.sin(k * Math.PI)
      item.children[2].rotation.z = 8 * k
    }
    renderer.render(world, camera)
  }
  function loop(ms) {
    frame = requestAnimationFrame(loop)
    if (ms - lastFrame < 30 || document.hidden) return
    lastFrame = ms
    draw(ms / 1000)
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
    const { part, mask } = hit.object.userData
    const normal = hit.object.worldToLocal(hit.point.clone()).normalize()
    const isSweet = part === ['ear', 'body', 'head'][config.pet.kind]
    if (kind === 'hand') {
      if (isSweet && ++p.strokes[3] >= 4 && !p.secret) {
        p.secret = true
        celebrate()
        callbacks.tip([config.name + ' нежится', 'Дай лапу!', 'Мур-р-р…'][config.pet.kind] + '  ♥')
      }
    } else if (!p.washed && (kind === 'sponge' || kind === 'foam')) {
      p.strokes[kind === 'foam' ? 1 : 0]++
      p.cleaned += mask.wipe(normal, kind === 'foam')
      if (p.cleaned >= p.total * 0.7 && p.strokes[0] + p.strokes[1] >= 8) {
        for (const m of animals[0].parts) m.userData.mask.reset(false)
        p.washed = true
        hint = false
        callbacks.tool('brush')
        callbacks.tip('Осталось расчесать шерстку')
        target = Math.round(angle / (Math.PI * 2)) * Math.PI * 2 - 0.19
      } else if (!hint && p.cleaned / p.total > 0.39) {
        hint = true
        callbacks.tip('Проведи по коврику, чтобы повернуть')
      }
    } else if (kind === 'brush') {
      if (p.washed) {
        p.strokes[2]++
        p.brushed = Math.min(1, p.strokes[2] / 70)
        if (p.brushed === 1) {
          p.finished = true
          celebrate()
          target = Math.round(angle / (Math.PI * 2)) * Math.PI * 2 - 0.19
          callbacks.done(p.strokes)
        }
      } else if (!hint) {
        hint = true
        callbacks.tip('Сначала смой грязь')
      }
    }
    callbacks.change({
      washed: p.washed,
      percent: Math.min(100, Math.floor(100 * (p.washed ? p.brushed : p.cleaned / (0.7 * p.total)))),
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
    if (config.mode === 'care' && !config.rotating) callbacks.cursor(point)
    if (config.mode === 'yard') {
      if (first) {
        if (h) {
          const animal = animals.find((a) => a.parts.includes(h.object))
          callbacks.choose(animal.slot)
        } else {
          food = project({ x: T.MathUtils.clamp(x, 0.33, 0.67), y: T.MathUtils.clamp(y, 0.5, 0.7) })
          food.from = item.position.clone()
          food.t = t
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
      callbacks.cursor(null)
    }
  }
  canvas.onpointerdown = down
  canvas.onpointermove = move
  canvas.onpointerup = canvas.onpointercancel = canvas.onlostpointercapture = up

  // Composite WebGL over the exact same crop used for the room.
  async function photo(pair = false) {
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
