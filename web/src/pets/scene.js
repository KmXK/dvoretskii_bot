import { inRoom, interpolateView, samePet, sceneFade, viewDuration } from './transitions'
import { backdrop, photoCrop, roomView } from './room'
import { supper, feedingPose } from './supper'
import { parcel } from './parcel'
import { carrier } from './carrier'
import { coatCoverage, nextView } from './coverage'
import * as T from 'three'
import { addSuds } from './fur'
import { careTools, leaves } from './care'
import { createPet, dispose, rug, rugs, toy } from './model'
import { washroom } from './washroom'
import { garden, tilt } from './garden'
import { yardBall, changeBall } from './yardBall'
import homeImage from './home.webp'
import mint from './mint.webp'
import moon from './moon.webp'
import winter from './winter.webp'
import yardImage from './yard.webp'

import greenhouse from './room3.webp'
import kitchen from './room4.webp'
import library from './room5.webp'

export const backgrounds = [homeImage, mint, moon, greenhouse, kitchen, library, yardImage, winter]
export const yardRoom = backgrounds.indexOf(yardImage)
export const backdrops = backgrounds.map((url, i) => backdrop(url, i >= yardRoom))

function sound() {
  let context, buffer, stroke, previous
  function release() {
    previous = null
    if (!stroke) return
    const t = context.currentTime
    stroke.gain.cancelScheduledValues(t)
    stroke.gain.setTargetAtTime(0, t, 0.024)
    stroke.source.stop(t + 0.14)
    stroke = null
  }
  function rustle(t) {
    if (!buffer) {
      buffer = context.createBuffer(1, context.sampleRate, context.sampleRate)
      const samples = buffer.getChannelData(0)
      for (let i = 0; i < samples.length; i++) samples[i] = Math.random() * 2 - 1
    }
    const source = context.createBufferSource()
    source.buffer = buffer
    source.loop = true
    const filter = context.createBiquadFilter()
    filter.type = 'bandpass'
    filter.Q.value = 0.83
    const volume = context.createGain()
    volume.gain.value = 0
    source.connect(filter).connect(volume).connect(context.destination)
    source.start(t)
    return { source, gain: volume.gain, frequency: filter.frequency }
  }
  function play(kind, point) {
    if (!window.AudioContext) return
    context ??= new AudioContext()
    if (context.state === 'suspended') context.resume()
    const t = context.currentTime
    if (kind === 'happy' || kind === 'foam') {
      if (kind === 'happy') release()
      else if (previous && t - previous.time < 0.16) return
      else previous = { time: t }
      const notes = kind === 'happy' ? [659, 831, 988] : [740]
      notes.forEach((hz, i) => {
        const start = t + i * 0.093
        const tone = context.createOscillator()
        const gain = context.createGain()
        tone.frequency.setValueAtTime(hz, start)
        if (kind === 'foam') tone.frequency.exponentialRampToValueAtTime(1100, start + 0.07)
        gain.gain.setValueAtTime(0, start)
        gain.gain.linearRampToValueAtTime(kind === 'happy' ? 0.09 : 0.035, start + 0.008)
        gain.gain.exponentialRampToValueAtTime(0.0001, start + 0.47)
        tone.connect(gain).connect(context.destination)
        tone.start(start)
        tone.stop(start + 0.48)
      })
      return
    }
    // Interpolated contact samples within one pointer event share an audio tick.
    if (previous?.point && t - previous.time < 0.009) return
    const speed = previous?.point
      ? Math.hypot(point.x - previous.point.x, point.y - previous.point.y) / (t - previous.time)
      : 100
    previous = { time: t, point }
    const intensity = Math.min(1, speed / 850)
    stroke ??= rustle(t)
    const hz = kind === 'hand' ? 185 : kind === 'brush' ? 3100 : 2250
    stroke.frequency.setTargetAtTime(hz * (0.73 + intensity * 0.36), t, 0.025)
    stroke.gain.cancelScheduledValues(t)
    stroke.gain.setTargetAtTime(0.048 + intensity * 0.151, t, 0.019)
    stroke.gain.setTargetAtTime(0, t + 0.069, 0.039)
  }
  return { play, release, dispose: () => context?.close() }
}

export function scene(canvas, callbacks) {
  const renderer = new T.WebGLRenderer({ canvas, alpha: true, antialias: true })
  const fade = sceneFade(canvas)
  const lowMotion = matchMedia('(prefers-reduced-motion: reduce)')
  const still = new T.OrthographicCamera(-2, 2, 3, -3, 0.1, 80)
  const orbit = new T.PerspectiveCamera(36, 1, 0.1, 40)
  let camera = still,
    pitch,
    desiredPitch,
    focus
  const world = new T.Scene()
  world.add(new T.HemisphereLight(0xfffaf1, 0xffd5bd, 1.95))
  const sun = new T.DirectionalLight(0xfff2dc, 2.1)
  sun.position.set(-4, 7, 5)
  world.add(sun)
  const daylight = new T.Vector3()
  const inverseView = new T.Quaternion()
  const windowLight = new T.Vector3(-0.74, 0.81, 0.27).normalize()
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
  let slowFrames = 0,
    reduced = false,
    pixelRatio = 1
  function detail(full) {
    const ratio = full ? pixelRatio : Math.min(pixelRatio * 0.86, 1)
    if (renderer.getPixelRatio() !== ratio) renderer.setPixelRatio(ratio)
    for (const pet of animals) pet.furDetail(full)
  }
  let view, cameraMove, aspect
  function fitToy() {
    if (item?.userData.margin) item.position.x = Math.min(1.373, width / 2 - item.userData.margin)
  }
  function frameRoom(next) {
    view = next
    height = view.height
    width = height * aspect
    Object.assign(still, {
      left: -width / 2,
      right: width / 2,
      top: height * view.floor,
      bottom: -height * (1 - view.floor),
    })
    still.position.set(0, view.elevation, 16)
    still.lookAt(0, 0, 0)
    still.updateProjectionMatrix()
    if (yardMotion) yardMotion.resize(width, height)
    else fitToy()
  }
  function resize(animate = false) {
    const w = canvas.clientWidth,
      h = canvas.clientHeight
    if (!w || !h) return
    cameraMove = null
    pixelRatio = Math.min(window.devicePixelRatio, 1.85, 1500 / Math.max(w, h))
    detail(!reduced)
    if (!animate) renderer.setSize(w, h, false)
    const tall = config.pet?.kind === 0 && config.pet.ears === 1
    if (camera === orbit) {
      focus = tall ? 1.49 : config.pet.kind === 0 ? 1.041 : 1.22
      height = Math.max(
        tall ? 5.85 : config.pet.kind === 0 ? 4 : 5.16,
        ((config.pet.kind === 0 && !tall ? 3.2 : 3.03) * h) / w,
      )
      width = (height * w) / h
      orbit.fov = T.MathUtils.radToDeg(2 * Math.atan(height / 16))
      // Leave space for the tool row when looking down over the paws.
      orbit.setViewOffset(w, h, 0, Math.min(31, h * 0.058), w, h)
      return
    }
    aspect = w / h
    const to = roomView(config.mode, tall, w, h)
    if (config.mode === 'box' || config.mode === 'ready') {
      Object.assign(to, { height: Math.max(8.65, 4.54 / aspect), floor: 0.602, elevation: 5.1 })
    } else if (config.mode === 'carrier') {
      to.height = Math.max(8.45, 5.98 / aspect)
    } else if (config.mode === 'yard') {
      Object.assign(to, {
        height: Math.max(9.2, 7.6 / aspect),
        floor: 0.634,
        elevation: (16 * tilt) / Math.sqrt(1 - tilt * tilt),
      })
    }
    if (animate && view && !lowMotion.matches) {
      cameraMove = { from: view, to, elapsed: 0 }
      frameRoom(view)
    } else frameRoom(to)
  }
  const observer = new ResizeObserver(() => resize())
  observer.observe(canvas)
  let food,
    dish,
    age = 0,
    crate,
    parcelMotion,
    completed

  const turnSpeed = 5.2
  function setMeal() {
    if (dish) dispose(dish)
    food = dish = null
    if (config.mode === 'meal') {
      dish = new T.Group()
      // Keep the bowl and the mouth in one coordinate system during turns.
      animals[0].root.add(dish)
      love = secret = jump = 0
      food = supper(dish, config.pet.kind, lowMotion.matches)
      const facing = config.pet.kind === 0 ? -0.115 : -0.38
      target = Math.round((angle - facing) / (2 * Math.PI)) * 2 * Math.PI + facing
      if (lowMotion.matches) angle = target
      else age = -Math.max(0, Math.abs(target - angle) / turnSpeed - 0.1)
    }
  }
  function setup(next) {
    if (config.mode === 'yard' && next.mode === 'yard' && config.pets === next.pets) {
      changeBall(item, next.ball)
      config.room = next.room
      config.ball = next.ball
      return
    }
    // Keep the camera and rug in place for the reward and the photo.
    if (config.mode === 'care' && progress.finished && next.mode === 'album') {
      config = next
      return
    }
    const sameModel = samePet(config.pet, next.pet)
    const sameRoom = config.room === next.room && config.toyId === next.toyId && config.rugId === next.rugId
    const shared = inRoom(config.mode) && inRoom(next.mode) && sameModel
    if (sameRoom && sameModel && config.mode === next.mode && (shared || parcelMotion)) return

    const opening = !!parcelMotion && !config.pet && !!next.pet && next.mode === 'box'
    pointer = null
    music.release()
    completed = false
    age = 0
    if (shared && sameRoom) {
      config = next
      setMeal()
      resize(true)
      draw(now())
      return
    }
    if (group && !opening && !lowMotion.matches) {
      // WebGL's default drawing buffer is discarded after compositing.
      renderer.render(world, camera)
      fade.capture(backdrops[config.room])
    }
    config = next
    tools?.dispose()
    if (group) dispose(group)
    yardMotion = item = null
    animals = []
    group = new T.Group()
    world.add(group)
    camera = next.mode === 'care' ? orbit : still
    orbit.zoom = 1
    pitch = desiredPitch = 0.328
    resize()
    const { mode, pets, pet, rugId, toyId } = config
    const wash = [0, 1, 2, 1, 0, 2][config.room]
    const evening = wash === 2
    sun.color.set(evening ? 0xffbe80 : 0xfff2dc)
    sun.position.set(evening ? -8 : -4, 7, 5)
    const yard = mode === 'yard',
      dirty = mode === 'box' || mode === 'care' || mode === 'album' || mode === 'invitation'
    world.background = mode === 'care' ? new T.Color([0xefbc9a, 0xb6d6c3, 0x85799c][wash]) : null
    if (mode === 'care') washroom(group, wash, rugs[rugId], images[yardRoom])
    else if (!['box', 'ready', 'carrier'].includes(mode)) {
      if (!yard) rug(group, rugId)
      item = yard ? yardBall(group, config.ball) : toy(group, toyId)
      if (!yard) fitToy()
    }
    animals = (yard ? pets : pet ? [pet] : []).map((p, i) => {
      const animal = createPet(group, p, dirty, yard)
      animal.slot = i
      return animal
    })
    parcelMotion =
      mode === 'box' || mode === 'ready' ? parcel(group, animals[0], opening, lowMotion.matches) : null
    if (parcelMotion) completed = !opening
    crate = mode === 'carrier' ? carrier(group, animals[0], pet) : null
    food = dish = null
    if (yard) {
      yardMotion = garden(animals, item)
      yardMotion.resize(width, height)
    }
    if (reduced) detail(false)
    tools = mode === 'care' ? careTools(world, camera, config.styles) : null
    group.traverse((m) => {
      const uniforms = m.material?.uniforms
      if (!uniforms?.dirt) return
      if (evening) uniforms.warm.value = 1
      if (tools) {
        uniforms.daylight.value = daylight
        uniforms.contact.value = tools.contact
        uniforms.foamColor.value = tools.foamColor
      }
    })
    debris = dirty && pet ? leaves(animals[0].parts) : null
    progress = {
      suds: tools ? animals[0].parts.filter((m) => m.userData.part !== 'tail').map(addSuds) : [],
      coverage: tools ? coatCoverage(animals[0].parts) : null,
      ratio: 0,
      stage: 'foam',
      rotated: false,
      guided: false,
      side: 1,
      secret: false,
      finished: false,
      dry: 0,
      portrait: 0,
      strokes: [0, 0, 0, 0],
    }
    if (mode === 'album' || mode === 'invitation') {
      debris.show(false)
      for (const m of animals[0].parts) m.userData.mask.reset(false)
    }
    if (!shared) angle = target = crate ? -0.34 : tools ? 0.48 : -0.115
    setMeal()
    love = jump = secret = 0
    hint = false
    if (mode === 'album') jump = now() + 0.625
    draw(now())
  }
  function draw(t, dt = 0) {
    age += dt
    if (cameraMove) {
      cameraMove.elapsed += dt
      frameRoom(interpolateView(cameraMove.from, cameraMove.to, cameraMove.elapsed))
      if (cameraMove.elapsed >= viewDuration) cameraMove = null
    }
    if (parcelMotion) {
      animals[0]?.animate(t, 0, 0, 0, 0, dt)
      if (parcelMotion(age) && !completed) {
        completed = true
        callbacks.revealed()
      }
      renderer.render(world, camera)
      return
    }
    if (!animals.length) return
    if (yardMotion) {
      yardMotion.update(dt)
    } else {
      angle += T.MathUtils.clamp((target - angle) * (1 - Math.exp(-dt * 12)), -dt * turnSpeed, dt * turnSpeed)
      const animal = animals[0]
      if (tools) {
        tools.animate(dt)
        if (dt > 0 && progress.finished && progress.dry < 1) {
          progress.dry = Math.min(1, progress.dry + dt / 0.64)
          animal.finishCoat(progress.dry)
        }
        // Give the ears space in flight, then move in for the head tilt.
        if (progress.finished && config.pet.kind === 0 && progress.portrait < 1) {
          progress.portrait = T.MathUtils.smoothstep(t - jump, -0.33, 0.26)
          orbit.zoom = 1 - 0.081 * T.MathUtils.smoothstep(progress.dry, 0, 1) + 0.081 * progress.portrait
          orbit.updateProjectionMatrix()
        }
        for (const m of animal.parts) m.userData.mask.fade(dt)
        if (progress.finished && config.pet.kind === 0) {
          // Follow the raised head as the rabbit lands and looks up.
          desiredPitch = 0.312 + 0.125 * T.MathUtils.smoothstep(t - jump, 0.04, 1)
        }
        pitch += (desiredPitch - pitch) * (1 - Math.exp(-dt * 12))
        orbit.position.set(0, focus + 8 * Math.sin(pitch), 8 * Math.cos(pitch))
        orbit.lookAt(0, focus, 0)
        group.rotation.y = angle
        // Keep the key light fixed in the room as it turns under the camera.
        daylight.copy(windowLight).applyQuaternion(group.quaternion)
        sun.position.copy(daylight).multiplyScalar(10)
        daylight.applyQuaternion(inverseView.copy(orbit.quaternion).invert())
      } else if (crate) {
        const departed = crate(dt, angle, config.leaving)
        if (!config.leaving) completed = false
        else if (departed && !completed) {
          completed = true
          callbacks.departed()
        }
      } else animal.root.rotation.y = angle
      const side = Math.abs(Math.sin(angle))
      const footprint = [tools ? 3.06 : 3.26, 3.21, 3.55][config.pet.kind]
      if (!crate) animal.root.scale.setScalar(Math.min(1, width / (2.78 + (footprint - 2.78) * side)))
      const flight = T.MathUtils.clamp((jump - t) * 1.6, 0, 1)
      const nibble = food ? feedingPose(age) : 0
      animal.animate(
        t,
        T.MathUtils.clamp((love - t) * 3, 0, 1),
        T.MathUtils.clamp((secret - t) * 2, 0, 1),
        0,
        4 * flight * (1 - flight),
        dt,
        0,
        0,
        nibble,
      )
      if (food && food(age, nibble, animal.head) && !completed) {
        completed = true
        callbacks.fed()
      }
    }
    renderer.render(world, camera)
  }
  function loop(ms) {
    frame = requestAnimationFrame(loop)
    if (document.hidden || config.reading) {
      lastFrame = 0
      return
    }
    const elapsed = lastFrame ? ms - lastFrame : 0
    const dt = T.MathUtils.clamp(elapsed / 1000, 0, 0.06)
    // Skip isolated hitches during shader compilation and after a hidden tab.
    if (!reduced && animals.length && lastFrame && elapsed < 400) {
      slowFrames = elapsed > 48 ? slowFrames + 1 : Math.max(0, slowFrames - 1)
      if (slowFrames >= 12) {
        reduced = true
        detail(false)
      }
    }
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
    if (p.finished || (kind !== 'hand' && kind !== p.stage)) return
    const { part } = hit.object.userData
    const radius = kind === 'brush' ? 0.409 : 0.45
    const stroke = () => {
      debris.sweep(hit.point, radius)
      let polished = false
      for (const m of animals[0].parts) {
        const local = m.worldToLocal(hit.point.clone())
        m.userData.mask.stroke(local, radius, kind)
        if (kind === 'brush') polished ||= m.userData.mask.brushedSurface
      }
      return polished
    }
    const isSweet = part === ['ear', 'body', 'head'][config.pet.kind]
    if (kind === 'hand') {
      if (isSweet && ++p.strokes[3] >= 4 && !p.secret) {
        p.secret = true
        celebrate()
        callbacks.tip(['Как приятно!', 'Дай лапу!', 'Мур-р-р…'][config.pet.kind] + '  ♥')
      }
    } else {
      const polished = stroke()
      if (kind === 'brush' && !polished) return
      const index = kind === 'foam' ? 1 : kind === 'sponge' ? 0 : 2
      const minimum = kind === 'brush' ? 28 : 8
      const count = ++p.strokes[index]
      const coverage = p.coverage(kind)
      p.ratio = Math.min(coverage.ratio, count / minimum)
      if (coverage.complete && count >= minimum) {
        tools.hide()
        if (kind !== 'brush') {
          for (const {
            userData: { mask },
          } of animals[0].parts) {
            if (kind === 'foam') mask.lather()
            else mask.rinse()
          }
          if (kind === 'sponge') {
            debris.show(false)
            for (const bubbles of p.suds) bubbles.visible = false
          }
          p.stage = kind === 'foam' ? 'sponge' : 'brush'
          p.guided = false
          p.ratio = 0
          callbacks.tip('')
          callbacks.tool(p.stage)
        } else {
          p.finished = true
          // Lift off once the camera has returned to the front.
          if (config.pet.kind === 0) {
            jump = t + 1.22
            animals[0].celebrate(jump)
          }
          if (config.sound) music.play('happy')
          if (config.pet.kind !== 0) desiredPitch = 0.272
          target = Math.round(angle / (Math.PI * 2)) * Math.PI * 2 - 0.045
          // A long session can exceed the server's per-tool telemetry limit.
          callbacks.done(p.strokes.map((count) => Math.min(count, 10000)))
        }
      } else if (!hint && !p.rotated && p.ratio > 0.52) {
        hint = true
        callbacks.tip('Веди по коврику вбок или вверх-вниз')
      }
    }
    const ratio = p.ratio
    if (ratio > 0.9 && !p.guided && !p.finished) {
      p.guided = true
      callbacks.tip('«Повернуть» покажет, где ещё осталось пройтись')
    }
    callbacks.change({
      stage: p.stage,
      percent: p.finished ? 100 : Math.min(99, Math.floor(100 * ratio)),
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
    if (kind === 'hand' || kind === 'brush') love = Math.max(love, t + 0.92)
    else if (kind === 'sponge' || kind === 'foam') love = Math.max(love, t + 0.17)
    if (config.sound && !progress.finished) music.play(kind, point)
    if (t - lastSpark > (kind === 'brush' ? 0.111 : 0.077)) {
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
    let h = hit(x, y)
    if (first && !h && config.mode === 'care') {
      // A fingertip can straddle the silhouette. Start an orbit only on clear ground.
      const dx = 18 / rect.width,
        dy = 18 / rect.height
      h = hit(x, y + dy) ?? hit(x, y - dy) ?? hit(x - dx, y) ?? hit(x + dx, y)
    }
    if (first) config.rotating = !!crate || (!h && config.mode !== 'yard')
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
      if (last) {
        if (tools) progress.rotated = true
        target += (point.x - last.x) * 0.014
        if (tools) desiredPitch = T.MathUtils.clamp(desiredPitch + (point.y - last.y) * 0.005, -0.056, 0.89)
      }
    } else if (h) {
      animals[0].stroke(h.object, t)
      if (config.mode === 'care') {
        // Sample long swipes between pointer events even on a slow device.
        if (last && config.tool !== 'hand') {
          const samples = Math.min(7, Math.ceil(Math.hypot(point.x - last.x, point.y - last.y) / 14))
          for (let i = 1; i < samples; i++) {
            const u = T.MathUtils.lerp(last.x, point.x, i / samples)
            const v = T.MathUtils.lerp(last.y, point.y, i / samples)
            const contact = hit(u / rect.width, v / rect.height)
            if (contact) clean(contact, config.tool, { x: u, y: v }, t)
          }
        }
        clean(h, config.tool, point, t)
      } else {
        effect('hand', point, t)
        if (h.object.userData.part === ['ear', 'body', 'head'][config.pet.kind]) secret = t + 1.3
      }
    }
    last = point
  }
  function down(e) {
    if (pointer != null || !animals.length || food || parcelMotion || config.leaving) return
    pointer = e.pointerId
    last = null
    canvas.setPointerCapture(pointer)
    move(e)
  }
  function up(e) {
    if (pointer === e.pointerId) {
      pointer = null
      music.release()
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
    if (reduced) detail(true)
    try {
      const w = Math.min(pair ? 640 : 960, Math.floor((1420 * canvas.width) / canvas.height))
      const h = Math.round((w * canvas.height) / canvas.width)
      out.width = w * (pair ? 2 : 1)
      out.height = h
      const crop = photoCrop(img, w, h, config.room >= yardRoom)
      for (let i = 0; i < (pair ? 2 : 1); i++) {
        ctx.save()
        ctx.translate(i * w, 0)
        ctx.beginPath()
        ctx.rect(0, 0, w, h)
        ctx.clip()
        ctx.drawImage(img, ...crop)
        if (pair) {
          animals[0].finishCoat(0)
          debris?.show(!i)
          for (const m of animals[0].parts) m.userData.mask.reset(!i)
        }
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
    } finally {
      if (pair && progress.finished) animals[0].finishCoat(progress.dry)
      if (reduced) detail(false)
    }
  }
  // Reuse the live renderer and lighting for the album prints.
  const prints = new Map()
  function portrait(pet) {
    const key = [pet.kind, pet.coat, pet.ears].join(':')
    if (prints.has(key)) return prints.get(key)
    const studio = new T.Scene()
    studio.add(world.children[0].clone(), sun.clone())
    const model = createPet(studio, { ...pet, bow: 0 })
    const top = pet.kind === 0 ? (pet.ears ? 3.7 : 2.38) : 3.05
    const lens = new T.OrthographicCamera(-top / 2, top / 2, top, 0, 0.1, 30)
    lens.position.set(0, 0, 10)
    model.root.rotation.y = -0.2
    const print = document.createElement('canvas')
    print.width = print.height = 228
    renderer.setViewport(0, 0, 228, 228)
    renderer.render(studio, lens)
    const size = Math.round(228 * renderer.getPixelRatio())
    print.getContext('2d').drawImage(canvas, 0, canvas.height - size, size, size, 0, 0, 228, 228)
    renderer.setViewport(0, 0, canvas.clientWidth, canvas.clientHeight)
    dispose(studio)
    draw(now())
    prints.set(key, print)
    return print
  }
  return {
    portrait,
    clear() {
      fade.cancel()
      if (group) dispose(group)
      animals = []
      yardMotion = item = null
      tools?.dispose()
      tools = null
      parcelMotion = cameraMove = food = dish = crate = null
      group = null
      config = {}
    },
    setup,
    photo,
    turn: () => {
      if (tools) {
        progress.rotated = true
        const { view } = progress.coverage(progress.stage)
        if (view && progress.ratio > 0.75) {
          const next = nextView(view, angle, pitch, progress.side)
          target = next.angle
          desiredPitch = next.pitch
          progress.side = next.side
          return
        }
      }
      target += Math.PI * 0.67
    },
    update(changes) {
      if (changes.sound === false) music.release()
      if (changes.leaving && !config.leaving) pointer = null
      Object.assign(config, changes)
    },
    destroy() {
      cancelAnimationFrame(frame)
      fade.cancel()
      observer.disconnect()
      music.dispose()
      tools?.dispose()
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
