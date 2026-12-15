import * as T from 'three'
import { dispose } from './model'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'

export function careTools(parent, camera) {
  const root = new T.Group()
  parent.add(root)
  root.visible = false
  const pad = new T.Group(),
    brush = new T.Group()
  root.add(pad, brush)
  function piece(group, geometry, color, x, y, z) {
    const material = new T.MeshStandardMaterial({
      color,
      roughness: 0.72,
      depthTest: false,
      depthWrite: false,
    })
    const m = new T.Mesh(geometry, material)
    group.add(m)
    m.position.set(x, y, z)
    m.renderOrder = 10 + group.children.length
    return m
  }
  const box = (g, color, w, h, d, r, x, y, z) =>
    piece(g, new RoundedBoxGeometry(w, h, d, 4, r), color, x, y, z)
  box(pad, 0x71bc99, 0.486, 0.397, 0.109, 0.052, 0, -0.015, 0.043)
  box(pad, 0x91cfaa, 0.494, 0.385, 0.137, 0.064, 0, 0.013, 0.128)
  const cloth = box(pad, 0xafe2bb, 0.503, 0.392, 0.133, 0.066, 0, 0.031, 0.195)
  const oval = (g, color, x, y, z, w, h, d) => {
    const m = piece(g, new T.SphereGeometry(1, 24, 16), color, x, y, z)
    m.scale.set(w, h, d)
    return m
  }
  oval(brush, 0x8c4c28, 0, 0, 0.035, 0.157, 0.213, 0.082)
  box(brush, 0xd78c46, 0.105, 0.397, 0.09, 0.044, 0, -0.286, 0.093)
  oval(brush, 0xe39c51, 0, 0, 0.114, 0.171, 0.217, 0.078)
  oval(brush, 0xffcb84, 0, 0, 0.155, 0.145, 0.186, 0.051)
  for (const s of [-1, 1]) oval(brush, 0xb96c39, s * 0.046, 0.009, 0.203, 0.022, 0.028, 0.006)
  oval(brush, 0xb96c39, 0, -0.046, 0.204, 0.043, 0.033, 0.006)
  const normal = new T.Vector3(),
    face = new T.Vector3(),
    axis = new T.Quaternion(),
    roll = new T.Quaternion()
  const z = new T.Vector3(0, 0, 1)
  let strokeAngle = 0
  return {
    dispose: () => dispose(root),
    hide() {
      root.visible = false
    },
    animate(dt) {
      if (root.visible) root.quaternion.slerp(axis, 1 - Math.exp(-dt * 21))
    },
    place(hit, tool, dx, dy) {
      if (!hit || tool === 'hand') {
        root.visible = false
        return
      }
      brush.visible = tool === 'brush'
      pad.visible = !brush.visible
      cloth.material.color.setHex(tool === 'foam' ? 0xd1efff : 0xafe2bb)
      normal.copy(hit.normal ?? hit.face.normal).transformDirection(hit.object.matrixWorld)
      face.copy(z).applyQuaternion(camera.quaternion)
      normal.lerp(face, brush.visible ? 0.29 : 0.39).normalize()
      axis.setFromUnitVectors(face, normal).multiply(camera.quaternion)
      // Let the handle trail the stroke. Rectangular cloth stays flatter.
      if (!root.visible) strokeAngle = brush.visible ? 0.54 : -0.16
      if (dx || dy) {
        const heading = Math.atan2(dx, -dy)
        const delta = heading - strokeAngle
        if (brush.visible)
          strokeAngle +=
            Math.atan2(Math.sin(delta), Math.cos(delta)) * Math.min(0.25, Math.hypot(dx, dy) / 65)
        else strokeAngle = -0.16 + 0.31 * Math.sin(heading)
      }
      roll.setFromAxisAngle(z, strokeAngle)
      axis.multiply(roll)
      root.position.copy(hit.point)
      if (!root.visible) root.quaternion.copy(axis)
      root.visible = true
    },
  }
}

// Attach each leaf to the actual mesh so it follows breathing and head turns.
export function leaves(parts) {
  const anchors = []
  for (const [part, x, z, color, angle] of [
    ['body', -0.32, -0.61, 0xaf6624, 0.53],
    ['body', 0.46, -0.39, 0xe6a638, -0.74],
    ['head', -0.318, 0.028, 0xa65a28, -0.38],
  ]) {
    const skin = parts.find((m) => m.userData.part === part)
    const ray = new T.Raycaster(new T.Vector3(x, 3, z), new T.Vector3(0, -1, 0))
    const hit = ray.intersectObject(skin, false)[0]
    if (!hit) continue
    const leaf = new T.Group()
    skin.add(leaf)
    leaf.position.copy(hit.point).addScaledVector(hit.face.normal, 0.024)
    leaf.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), hit.face.normal)
    leaf.rotateY(angle)
    leaf.rotateX(0.41)
    const blade = new T.Shape()
    blade.moveTo(0, -0.116)
    blade.bezierCurveTo(-0.11, -0.043, -0.092, 0.056, 0, 0.146)
    blade.bezierCurveTo(0.091, 0.059, 0.11, -0.04, 0, -0.116)
    const mesh = new T.Mesh(
      new T.ShapeGeometry(blade),
      new T.MeshStandardMaterial({ color, side: T.DoubleSide }),
    )
    mesh.rotation.x = -Math.PI / 2
    leaf.add(mesh)
    const stem = new T.Mesh(
      new T.CylinderGeometry(0.004, 0.008, 0.252, 5),
      new T.MeshBasicMaterial({ color: 0x82421f }),
    )
    stem.rotation.x = -Math.PI / 2
    stem.position.set(0, 0.004, 0.041)
    leaf.add(stem)
    anchors.push(leaf)
  }
  return {
    sweep(point, radius) {
      for (const leaf of anchors)
        if (leaf.visible && leaf.getWorldPosition(new T.Vector3()).distanceTo(point) < radius + 0.09)
          leaf.visible = false
    },
    show(visible) {
      for (const leaf of anchors) leaf.visible = visible
    },
  }
}
