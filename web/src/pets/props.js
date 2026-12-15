import * as T from 'three'
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js'

export function part(parent, geometry, color, x, y, z) {
  const mesh = new T.Mesh(geometry, new T.MeshPhongMaterial({ color, shininess: 22, specular: 0x171311 }))
  mesh.position.set(x, y, z)
  parent.add(mesh)
  return mesh
}

export function block(parent, color, x, y, z, w, h, d, radius = 0.025) {
  return part(parent, new RoundedBoxGeometry(w, h, d, 2, radius), color, x, y, z)
}

export function paw(parent, color, x, y, z, size) {
  for (const [dx, dy, r, angle] of [
    [0, -0.32, 0.54, 0],
    [-0.71, 0.16, 0.234, 0.5],
    [-0.27, 0.65, 0.24, 0.17],
    [0.27, 0.65, 0.24, -0.17],
    [0.71, 0.16, 0.234, -0.5],
  ]) {
    const pad = part(parent, new T.SphereGeometry(r * size, 16, 12), color, x + dx * size, y + dy * size, z)
    pad.scale.set(1, dx ? 1.3 : 0.87, 0.32)
    pad.rotation.z = angle
  }
}

export function shadow(parent, x = 0, z = 0, w = 3.1, d = 3.8, inner = 0.2) {
  const geo = new T.PlaneGeometry(w, d)
  const mat = new T.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    uniforms: { contact: { value: 1 }, inner: { value: inner } },
    vertexShader: `varying vec2 v;void main(){v=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
    fragmentShader: `uniform float contact;uniform float inner;varying vec2 v;void main(){float r=length(v-.5)*2.;
    gl_FragColor=vec4(.31,.14,.066,.46*contact*(1.-smoothstep(inner,.94,r)));}`,
  })
  const m = new T.Mesh(geo, mat)
  parent.add(m)
  m.position.set(x, 0.018, z)
  m.rotation.x = -Math.PI / 2
  return m
}
