import { Matrix4, Ray, Vector3 } from 'three'
import { base, unit } from './parkModel.js'
import { depthMask } from './parkDepth.js'
import { obstaclesFromDepth } from './parkInput.js'

export function tablePose(frame, source, space) {
  for (const result of frame.getHitTestResults(source)) {
    const pose = result.getPose(space)
    // The local Y axis is the surface normal. Ignore walls and steep slopes.
    if (pose && pose.transform.matrix[5] > 0.96) return pose.transform.position
  }
}

export function parkXR(renderer, overlay, park, marker, input, play, status, tap, report = () => {}) {
  const xr = renderer.xr
  xr.enabled = true
  xr.setReferenceSpaceType('local')
  xr.setFramebufferScaleFactor(0.85)
  let session, source, disposed, pending, placed, lastSample, handSource
  let occlude = true,
    vision,
    hands,
    generation = 0
  const inverse = new Matrix4()
  const masks = []
  function clearMasks() {
    generation++
    vision?.dispose()
    vision = null
    report(null)
    for (const mask of masks) mask.dispose()
    masks.length = 0
  }
  function scan() {
    clearMasks()
    input.reset()
    play.obstacles = []
    play.lure = null
    lastSample = -Infinity
    placed = park.visible = marker.visible = false
    status('scan')
  }
  function hasDepth() {
    return session.enabledFeatures?.includes('depth-sensing') && session.depthUsage === 'cpu-optimized'
  }
  function place() {
    if (!marker.visible) return
    park.position.copy(marker.position)
    park.position.y += base * unit
    park.rotation.y = marker.rotation.y
    park.scale.setScalar(unit)
    park.updateMatrixWorld()
    inverse.copy(park.matrixWorld).invert()
    marker.visible = false
    placed = park.visible = true
    status(hasDepth() ? 'placedDepth' : 'placed')
    if (hands) {
      if (!session.enabledFeatures?.includes('camera-access')) {
        if (!session.enabledFeatures?.includes('hand-tracking')) report('failed')
        return
      }
      const id = generation
      report('loading')
      import('./parkVision.js')
        .then(({ parkVision }) => {
          if (id === generation) vision = parkVision(renderer, input, inverse, report, park)
        })
        .catch(() => {
          if (id === generation) report('failed')
        })
    }
  }
  function select(event) {
    if (session.domOverlayState) return
    if (!placed) return place()
    if (event.inputSource.hand) return
    const pose = event.frame.getPose(event.inputSource.targetRaySpace, xr.getReferenceSpace())
    if (pose) {
      const matrix = new Matrix4().fromArray(pose.transform.matrix).premultiply(inverse)
      const ray = new Ray(new Vector3(), new Vector3(0, 0, -1)).applyMatrix4(matrix)
      if (ray.direction.y < 0) tap(ray.at(-ray.origin.y / ray.direction.y, new Vector3()))
    }
  }
  function ended() {
    restore('preview')
  }

  function restore(mode) {
    clearTimeout(pending?.timer)
    pending = null
    session?.removeEventListener('end', ended)
    clearMasks()
    input.reset()
    play.obstacles = []
    play.lure = null
    source?.cancel()
    session?.removeEventListener('select', select)
    session = source = handSource = null
    marker.visible = placed = false
    park.visible = true
    park.position.set(0, 0, 0)
    park.rotation.y = 0
    park.scale.setScalar(1)
    if (!disposed) status(mode)
  }

  function stop(mode = 'preview') {
    const current = session
    restore(mode)
    return current?.end().catch(() => {})
  }

  async function start(basic = false, withHands = false) {
    if (session || pending || disposed) return
    // requestSession cannot be aborted. Retire this attempt on timeout and close
    // any session it delivers later without disturbing a retry or camera preview.
    const attempt = { timer: setTimeout(() => stop('timeout'), 12000) }
    pending = attempt
    status('starting')
    try {
      const options = {
        requiredFeatures: ['hit-test'],
        optionalFeatures: ['dom-overlay'],
        domOverlay: { root: overlay },
      }
      hands = withHands
      if (hands) options.optionalFeatures.push('camera-access')
      if (!basic) {
        options.optionalFeatures.push('depth-sensing', 'hand-tracking')
        options.depthSensing = {
          usagePreference: ['cpu-optimized'],
          dataFormatPreference: ['luminance-alpha', 'float32'],
        }
      }
      const next = await navigator.xr.requestSession('immersive-ar', options)
      if (pending !== attempt) return next.end().catch(() => {})
      session = next
      clearTimeout(attempt.timer)
      attempt.timer = setTimeout(() => stop('timeout'), 12000)
      scan()
      next.addEventListener('end', ended, { once: true })
      await xr.setSession(next)
      if (session !== next) return
      const space = await next.requestReferenceSpace('viewer')
      if (session !== next) return
      const hits = await next.requestHitTestSource({ space })
      if (session !== next) return hits.cancel()
      source = hits
      next.addEventListener('select', select)
      clearTimeout(attempt.timer)
      pending = null
    } catch (error) {
      if (pending !== attempt) return
      const denied = error.name === 'NotAllowedError' || error.name === 'SecurityError'
      stop(denied ? 'denied' : error.name === 'InvalidStateError' ? 'busy' : 'unsupported')
    }
  }

  function update(frame, time) {
    if (!session) return
    for (const mask of masks) mask.mesh.visible = false
    const space = xr.getReferenceSpace()
    const pose = frame.getViewerPose(space)
    if (!source || !pose) {
      vision?.update(null, time, false)
      input.reset()
      play.obstacles = []
      if (marker.visible) {
        marker.visible = false
        status('scan')
      }
      return
    }
    if (!placed) {
      const position = tablePose(frame, source, space)
      if (!!position !== marker.visible) status(position ? 'ready' : 'scan')
      marker.visible = !!position
      if (position) {
        marker.position.copy(position)
        const view = pose.transform.position
        marker.rotation.y = Math.atan2(view.x - position.x, view.z - position.z)
      }
      return
    }

    // Keep an active grip on the same hand, regardless of input source order.
    let closest,
      gap = Infinity
    for (const controller of session.inputSources) {
      if (!controller.hand || (play.held?.hand && controller !== handSource)) continue
      const tip = (name) => {
        const joint = frame.getJointPose(controller.hand.get(name), space)
        return joint && new Vector3().copy(joint.transform.position).applyMatrix4(inverse)
      }
      const thumb = tip('thumb-tip'),
        index = tip('index-finger-tip')
      if (!thumb || !index) continue
      const distance = thumb.distanceTo(index)
      if (distance < gap) {
        closest = { controller, thumb, index }
        gap = distance
      }
    }
    if (handSource !== closest?.controller) {
      input.hand()
      handSource = closest?.controller
    }
    let handRegion
    if (closest) {
      vision?.dispose()
      vision = null
      if (hands) report('native')
      input.hand(closest.thumb, closest.index)
    } else if (vision && pose.views[0]) handRegion = vision.update(pose.views[0], time, occlude)
    if (!hasDepth()) return
    // Refresh occlusion every frame. Steering can use a slower, coarser sample.
    for (const [eye, view] of pose.views.entries()) {
      const depth = frame.getDepthInformation?.(view)
      const mask = (masks[eye] ??= depthMask(park, eye))
      mask.update(view, depth, session.depthDataFormat, time, eye === 0 ? handRegion : null)
      if (!eye && !mask.mesh.visible) play.obstacles = []
      else if (!eye && time - lastSample >= 110) {
        lastSample = time
        play.obstacles = obstaclesFromDepth(view, mask, inverse)
      }
      if (!occlude) mask.mesh.visible = false
    }
  }

  return {
    start,
    update,
    scan,
    place,
    setOcclusion(enabled) {
      occlude = enabled
    },
    get active() {
      return !!session
    },
    stop,
    dispose() {
      disposed = true
      stop()
    },
  }
}
