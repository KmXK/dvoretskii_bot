import * as T from 'three'
import { garden, tilt } from './garden.js'
import { yardBall } from './yardBall.js'
import { createPet, dispose } from './model.js'
import { height, width, edgeX, edgeZ, corner, landscape, mushroom, placementMarker } from './parkModel.js'
import { parkInput } from './parkInput.js'
import { parkXR } from './parkXR.js'

export function createPark(canvas, overlay, pets, ball, status, report, hearts) {
  const renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true })
  const world = new T.Scene()
  const park = new T.Group()
  const sun = new T.DirectionalLight(0xffefd7, 2.15)
  sun.position.set(-5, 8, 3)
  world.add(park, sun, new T.HemisphereLight(0xfff9fa, 0xffdfce, 1.86))
  landscape(park)
  const prop = mushroom(park)
  const obstacle = { x: 0, z: 0, radius: 0.6 }
  const marker = placementMarker()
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
    if (Math.abs(point.x) > edgeX || Math.abs(point.z) > edgeZ) return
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

  // Project after rendering so the hearts use this frame's XR camera.
  const heartPoint = new T.Vector3()
  function updateHearts(lens) {
    if (!hearts) return
    const pet = play.stroked
    if (!park.visible || !pet || !play.affection || !lens) {
      hearts.hidden = true
      return
    }
    heartPoint.set(0, 2.45, 0).applyMatrix4(pet.root.matrixWorld).project(lens)
    hearts.hidden = Math.abs(heartPoint.z) > 1 || Math.abs(heartPoint.x) > 1 || Math.abs(heartPoint.y) > 1
    hearts.style.left = (heartPoint.x + 1) * 50 + '%'
    hearts.style.top = (1 - heartPoint.y) * 50 + '%'
    hearts.style.opacity = Math.min(1, play.affection * 4)
  }

  const camera = new T.PerspectiveCamera(36, 1, 0.1, 200)
  const xrCamera = new T.PerspectiveCamera(50, 1, 0.02, 12)
  const ar = parkXR(renderer, overlay, park, marker, input, play, status, tap, report)
  function aim() {
    const distance = Math.max(31, 34 / camera.aspect)
    const sin = Math.abs(Math.sin(angle)),
      cos = Math.abs(Math.cos(angle))
    // Frame the rounded corners throughout an orbit, including the long axis.
    const across = (edgeX - corner) * cos + (edgeZ - corner) * sin + corner
    const along = (edgeX - corner) * sin + (edgeZ - corner) * cos + corner
    const halfView = Math.max(along * (camera.aspect >= 1.25 ? 1.21 : 1.52), (across * 1.14) / camera.aspect)
    camera.fov = T.MathUtils.radToDeg(2 * Math.atan(halfView / distance))
    camera.updateProjectionMatrix()
    camera.position.set(
      Math.sin(angle) * distance * 0.73,
      0.6 + distance * 0.683,
      Math.cos(angle) * distance * 0.73,
    )
    camera.lookAt(0, 0.75, 0)
    camera.updateMatrixWorld()
  }
  function resize() {
    if (ar.active) return
    const { clientWidth: w, clientHeight: h } = canvas
    if (!w || !h) return
    camera.aspect = w / h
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
    updateHearts(frame ? renderer.xr.getCamera().cameras[0] : camera)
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
