import * as T from 'three'
import { toolStyle } from './toolStyles'
import { dispose } from './model'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'

export function careTools(parent, camera, styles) {
  const soap = toolStyle('foam', styles.foam)
  const sponge = toolStyle('sponge', styles.sponge)
  const wood = toolStyle('brush', styles.brush)
  const root = new T.Group()
  parent.add(root)
  root.visible = false
  const pad = new T.Group(),
    brush = new T.Group()
  const foam = new T.Group()
  root.add(pad, brush, foam)
  function piece(group, geometry, color, x, y, z, count) {
    const material = new T.MeshStandardMaterial({
      color,
      roughness: 0.72,
      // Draw after the translucent paw shadows, even at floor level.
      transparent: true,
      depthTest: false,
      depthWrite: false,
    })
    const m = count ? new T.InstancedMesh(geometry, material, count) : new T.Mesh(geometry, material)
    group.add(m)
    m.position.set(x, y, z)
    m.renderOrder = 10 + group.children.length
    return m
  }
  const box = (g, color, w, h, d, r, x, y, z) =>
    piece(g, new RoundedBoxGeometry(w, h, d, 4, r), color, x, y, z)
  box(pad, sponge.dark, 0.486, 0.397, 0.109, 0.052, 0, -0.015, 0.043)
  box(pad, sponge.dark, 0.494, 0.385, 0.137, 0.064, 0, 0.013, 0.128)
  const cloth = box(pad, sponge.light, 0.535, 0.439, 0.16, 0.08, 0, 0.031, 0.195)
  // Shallow creases across the folded cloth, in its own local coordinates.
  const fabric = cloth.geometry.attributes.position
  const shades = new Float32Array(fabric.count * 3)
  for (let i = 0; i < fabric.count; i++) {
    const x = fabric.getX(i),
      y = fabric.getY(i),
      z = fabric.getZ(i)
    const fold = Math.sin(29 * x + 7 * y) * Math.sin(34 * y - 5 * x)
    const shade = 0.91 + 0.08 * fold + 0.035 * Math.cos(61 * x - 33 * y)
    shades.fill(shade, 3 * i, 3 * i + 3)
    fabric.setZ(i, z + 0.009 * fold)
  }
  cloth.geometry.setAttribute('color', new T.BufferAttribute(shades, 3))
  cloth.material.vertexColors = true
  const oval = (g, color, x, y, z, w, h, d) => {
    const m = piece(g, new T.SphereGeometry(1, 24, 16), color, x, y, z)
    m.scale.set(w, h, d)
    return m
  }
  for (const x of [-0.17, 0.17])
    for (const y of [-0.06, 0.11]) {
      oval(pad, sponge.dark, x, y, 0.28, 0.027, 0.024, 0.006)
    }
  const foamTint = new T.Color(soap.light).lerp(new T.Color(0xffffff), 0.58)
  for (const [x, y, r, z = 0.07] of [
    [-0.17, 0.04, 0.13],
    [0.16, -0.03, 0.15],
    [0.08, 0.14, 0.12],
    [-0.09, -0.12, 0.115],
    [0.26, 0.19, 0.05],
    [-0.24, 0.21, 0.038],
    [0, 0, 0.165, 0.15],
  ]) {
    const bubble = oval(foam, foamTint, x, y, z, r, r, r)
    bubble.material.opacity = 0.83
    bubble.material.roughness = 0.16
    oval(foam, 0xffffff, x - r * 0.27, y + r * 0.48, z + r * 0.83, r * 0.19, r * 0.15, r * 0.09)
  }
  const tiny = piece(foam, new T.SphereGeometry(1, 12, 8), 0xffffff, 0, 0, 0, 36)
  tiny.material.opacity = 0.76
  tiny.material.roughness = 0.12
  const transform = new T.Matrix4(),
    tint = new T.Color(soap.light)
  for (let i = 0; i < tiny.count; i++) {
    const a = i * 2.4
    const d = 0.12 + (0.15 * (i % 7)) / 6
    const r = 0.016 + (0.028 * (i % 5)) / 4
    transform.makeScale(r, r, r).setPosition(d * Math.cos(a), d * Math.sin(a) * 0.78, 0.28 - 0.26 * d)
    tiny.setMatrixAt(i, transform)
    tiny.setColorAt(i, i % 3 ? foamTint : tint)
  }
  // Pale bristles beneath the wooden back and a tapered handle.
  oval(brush, 0xffe6b2, 0, 0, 0.024, 0.142, 0.188, 0.06)
  oval(brush, wood.dark, 0, -0.246, 0.076, 0.051, 0.216, 0.042)
  oval(brush, wood.light, 0, -0.401, 0.076, 0.065, 0.084, 0.046)
  oval(brush, wood.dark, 0, 0, 0.07, 0.148, 0.196, 0.049)
  oval(brush, wood.light, 0, 0, 0.092, 0.149, 0.198, 0.044)
  function emblem(group, style, scale, z) {
    if (!style.badge) return
    const points = style.badge.map(([x, y]) => new T.Vector2(x * scale, -y * scale))
    const shape = new T.Shape(points)
    const stamp = piece(
      group,
      new T.ExtrudeGeometry(shape, {
        depth: 0.008,
        bevelSegments: 2,
        bevelSize: 0.006,
        bevelThickness: 0.004,
      }),
      0xfff4cd,
      0,
      0,
      z,
    )
    stamp.material.side = T.DoubleSide
  }
  emblem(foam, soap, 0.011, 0.31)
  emblem(pad, sponge, 0.012, 0.28)
  emblem(brush, wood, 0.009, 0.134)
  const normal = new T.Vector3(),
    face = new T.Vector3(),
    axis = new T.Quaternion(),
    roll = new T.Quaternion()
  const z = new T.Vector3(0, 0, 1)
  // World-space contact centre and radius shared by the coat and its fibres.
  const contact = new T.Vector4(0, 0, 0, 0)
  let strokeAngle = 0
  return {
    contact,
    foamColor: new T.Color(soap.light).convertLinearToSRGB(),
    dispose: () => dispose(root),
    hide() {
      contact.w = 0
      root.visible = false
    },
    animate(dt) {
      if (root.visible) root.quaternion.slerp(axis, 1 - Math.exp(-dt * 21))
    },
    place(hit, tool, dx, dy) {
      if (!hit || tool === 'hand') {
        this.hide()
        return
      }
      brush.visible = tool === 'brush'
      pad.visible = tool === 'sponge'
      foam.visible = tool === 'foam'
      normal.copy(hit.normal ?? hit.face.normal).transformDirection(hit.object.matrixWorld)
      face.copy(z).applyQuaternion(camera.quaternion)
      normal.lerp(face, brush.visible ? 0.21 : 0.33).normalize()
      axis.setFromUnitVectors(face, normal).multiply(camera.quaternion)
      // Let the handle trail the stroke. Rectangular cloth stays flatter.
      if (!root.visible) strokeAngle = brush.visible ? 0.54 : -0.16
      if (dx || dy) {
        const heading = Math.atan2(-dx, -dy)
        const delta = heading - strokeAngle
        if (brush.visible)
          strokeAngle +=
            Math.atan2(Math.sin(delta), Math.cos(delta)) * Math.min(0.25, Math.hypot(dx, dy) / 65)
        else strokeAngle = -0.16 + 0.31 * Math.sin(heading)
      }
      roll.setFromAxisAngle(z, strokeAngle)
      axis.multiply(roll)
      contact.set(hit.point.x, hit.point.y, hit.point.z, brush.visible ? 0.28 : 0.37)
      root.position.copy(hit.point).addScaledVector(normal, -0.024)
      if (!root.visible) root.quaternion.copy(axis)
      root.visible = true
    },
  }
}

// Attach each leaf to the actual mesh so it follows breathing and head turns.
export function leaves(parts) {
  const anchors = []
  for (const [part, x, z, color, angle] of [
    ['body', 0.16, -0.664, 0x9f5425, 0.53],
    ['body', 0.48, -0.56, 0xe6a638, -0.74],
    ['body', -0.215, -1.148, 0x99512c, -0.38],
  ]) {
    const skin = parts.find((m) => m.userData.part === part)
    const ray = new T.Raycaster(new T.Vector3(x, 3, z), new T.Vector3(0, -1, 0))
    const hit = ray.intersectObject(skin, false)[0]
    if (!hit) continue
    const leaf = new T.Group()
    skin.add(leaf)
    leaf.position.copy(hit.point).addScaledVector(hit.face.normal, 0.086)
    leaf.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), hit.face.normal)
    leaf.rotateY(angle)
    leaf.rotateX(0.63)
    const blade = new T.Shape()
    blade.moveTo(0, -0.116)
    blade.quadraticCurveTo(-0.095, -0.076, -0.113, 0.04)
    blade.lineTo(-0.052, 0.035)
    blade.quadraticCurveTo(-0.045, 0.116, 0, 0.181)
    blade.quadraticCurveTo(0.045, 0.116, 0.052, 0.035)
    blade.lineTo(0.113, 0.04)
    blade.quadraticCurveTo(0.095, -0.076, 0, -0.116)
    const mesh = new T.Mesh(
      new T.ShapeGeometry(blade),
      new T.MeshStandardMaterial({ color, side: T.DoubleSide }),
    )
    const positions = mesh.geometry.attributes.position
    for (let i = 0; i < positions.count; i++) {
      positions.setZ(i, Math.abs(positions.getX(i)) * 0.47)
    }
    mesh.geometry.computeVertexNormals()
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
