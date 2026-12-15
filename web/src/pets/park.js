import * as T from 'three'
import { garden, tilt } from './garden.js'
import { yardBall } from './yardBall.js'
import { createPet, dispose } from './model.js'
import { height, width, landscape, mushroom } from './parkModel.js'
import { parkInput } from './parkInput.js'
import { parkXR } from './parkXR.js'

export function createPark(canvas, overlay, pets, ball, status) {
  const renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true })
  const world = new T.Scene()
  const park = new T.Group()
  const sun = new T.DirectionalLight(0xffefd7, 2.15)
  sun.position.set(-5, 8, 3)
  world.add(park, sun, new T.HemisphereLight(0xfff9fa, 0xffdfce, 1.86))
  landscape(park)
  const prop = mushroom(park)
  const obstacle = { x: 0, z: 0, radius: 0.6 }
  const marker = new T.Mesh(new T.RingGeometry(0.052, 0.06, 48), new T.MeshBasicMaterial({ color: 0xffffff }))
  marker.rotation.x = -Math.PI / 2
  marker.visible = false
  world.add(marker)
  const animals = pets.map((pet) => createPet(park, pet, false, true))
  const play = { obstacles: [], lure: null, held: null }
  const motion = garden(animals, yardBall(park, ball), play)
  motion.resize(width, height)
  const input = parkInput(animals, play)
  let tool = 'ball',
    last,
    callTime = 0,
    angle = 0,
    drag
  const signal = new T.Mesh(
    new T.RingGeometry(0.4, 0.49, 40),
    new T.MeshBasicMaterial({ color: 0xfffaf0, transparent: true }),
  )
  signal.rotation.x = -Math.PI / 2
  park.add(signal)
  function tap(point) {
    if (Math.max(Math.abs(point.x), Math.abs(point.z)) > 5.2) return
    play.lure = null
    if (tool === 'mushroom') {
      prop.visible = !prop.visible || prop.position.distanceTo(point) > 0.8
      prop.position.copy(point)
      obstacle.x = point.x
      obstacle.z = point.z
    } else if (tool === 'call') {
      play.lure = point
      callTime = 4
    } else motion.toss(point.x / width + 0.5, (point.z * tilt) / height + 0.634)
  }

  const camera = new T.PerspectiveCamera(36, 1, 0.1, 120)
  const xrCamera = new T.PerspectiveCamera(50, 1, 0.02, 12)
  const ar = parkXR(renderer, overlay, park, marker, input, play, status, tap)
  function aim() {
    const distance = Math.max(19, 20.7 / camera.aspect)
    camera.position.set(
      Math.sin(angle) * distance * 0.79,
      0.6 + distance * 0.613,
      Math.cos(angle) * distance * 0.79,
    )
    camera.lookAt(0, 0.75, 0)
    camera.updateMatrixWorld()
  }
  function resize() {
    if (ar.active) return
    const { clientWidth: w, clientHeight: h } = canvas
    if (!w || !h) return
    camera.aspect = w / h
    camera.fov = T.MathUtils.radToDeg(
      2 *
        Math.atan(
          Math.max(camera.aspect >= 1.25 ? 6.9 : 8.6, 6.24 / camera.aspect) /
            Math.max(19, 20.7 / camera.aspect),
        ),
    )
    camera.updateProjectionMatrix()
    aim()
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2, 1700 / Math.max(w, h)))
    renderer.setSize(w, h, false)
  }
  const observer = new ResizeObserver(resize)
  observer.observe(canvas)
  function ended() {
    requestAnimationFrame(resize)
  }
  renderer.xr.addEventListener('sessionend', ended)
  resize()

  function pointer(e) {
    if (e.target !== overlay || !park.visible || e.button > 0) return
    const down = e.type === 'pointerdown'
    if (down) {
      overlay.setPointerCapture(e.pointerId)
      drag = !ar.active && e.isPrimary ? { id: e.pointerId, x: e.clientX, angle } : null
    } else if (!overlay.hasPointerCapture(e.pointerId)) return
    const rect = overlay.getBoundingClientRect()
    if (drag?.id === e.pointerId) {
      angle = drag.angle - ((e.clientX - drag.x) * 4) / rect.width
      aim()
    }
    const ray = new T.Raycaster()
    const lens = ar.active ? renderer.xr.getCamera().cameras[0] : camera
    if (!lens) return
    ray.setFromCamera(
      {
        x: (2 * (e.clientX - rect.x)) / rect.width - 1,
        y: 1 - (2 * (e.clientY - rect.y)) / rect.height,
      },
      lens,
    )
    const localRay = ray.ray.applyMatrix4(park.matrixWorld.clone().invert())
    input.touch(e.pointerId, localRay, e.clientX, e.clientY, down, e.pointerType === 'mouse')
    if (play.held) drag = null
  }
  function release(e) {
    const hit = input.release(e.pointerId, e.type !== 'pointerup')
    if (hit && park.visible) tap(hit)
    if (drag?.id === e.pointerId) drag = null
  }
  const events = new AbortController()
  for (const type of ['pointerdown', 'pointermove', 'pointerup', 'pointercancel', 'lostpointercapture'])
    overlay.addEventListener(type, type === 'pointerdown' || type === 'pointermove' ? pointer : release, {
      signal: events.signal,
    })
  overlay.addEventListener('beforexrselect', (e) => e.preventDefault(), { signal: events.signal })
  window.addEventListener('blur', input.reset, { signal: events.signal })
  renderer.setAnimationLoop((time, frame) => {
    const dt = last ? T.MathUtils.clamp((time - last) / 1000, 0, 0.08) : 0
    last = time
    if (frame) ar.update(frame, time)
    if (park.visible) {
      callTime -= dt
      if (callTime < 0) play.lure = null
      signal.visible = !!play.lure
      if (play.lure) {
        signal.position.set(play.lure.x, 0.03, play.lure.z)
        signal.scale.setScalar(1.7 - (callTime % 1))
        signal.material.opacity = callTime % 1
      }
      if (prop.visible) play.obstacles.push(obstacle)
      motion.update(dt)
      if (prop.visible) play.obstacles.pop()
      for (const animal of animals)
        animal.shade.position.y = 0.018 - animal.root.position.y / animal.root.scale.x
    }
    renderer.render(world, frame ? xrCamera : camera)
  })

  return {
    ar,
    choose(id) {
      tool = id
    },
    destroy() {
      events.abort()
      observer.disconnect()
      renderer.xr.removeEventListener('sessionend', ended)
      renderer.setAnimationLoop(null)
      ar.dispose()
      dispose(world)
      renderer.dispose()
    },
  }
}
