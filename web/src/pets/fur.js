import * as T from 'three'

// Base, second colour, markings (blaze, spots, mask, tabby, blanket).
export const coats = [
  ['Карамель', '#efad6e', '#bc6434', 1],
  ['Снежок', '#fff8ed', '#f3dbc9', 0],
  ['Черника', '#565168', '#302e46', 1],
  ['Капучино', '#dab491', '#825242', 2],
  ['Мандарин', '#ffa758', '#c36232', 4],
  ['Туман', '#b4bbc8', '#77798a', 1],
  ['Пломбир', '#fff1db', '#73504c', 3],
  ['Орео', '#fff9f0', '#413b45', 2],
  ['Корица', '#af6649', '#67372e', 5],
  ['Персик', '#ffd6aa', '#ea9164', 0],
  ['Латте', '#f6dbbf', '#b4846c', 4],
  ['Панда', '#fbf7f5', '#484353', 3],
  ['Трюфель', '#634038', '#362731', 0],
  ['Ириска', '#fff5e0', '#e99248', 2],
  ['Сильвер', '#a6a6b0', '#5a5868', 4],
  ['Розовое облако', '#ffced1', '#dc819d', 1],
  ['Лаванда', '#d2bcf0', '#8e79b8', 5],
  ['Мята', '#bcdfd7', '#67aca4', 1],
]

const W = 128,
  H = 64
const normals = Array.from({ length: W * H }, (_, i) => {
  const phi = (((i % W) + 0.5) * 2 * Math.PI) / W,
    theta = Math.PI * (1 - (Math.floor(i / W) + 0.5) / H)
  return new T.Vector3(-Math.cos(phi) * Math.sin(theta), Math.cos(theta), Math.sin(phi) * Math.sin(theta))
})

// A texel represents a direction on a unit sphere. Painting by dot product
// keeps a stroke continuous over both the UV seam and poles.
export function dirt(part, dirty) {
  const data = new Uint8Array(W * H * 4)
  const texture = new T.DataTexture(data, W, H)
  texture.magFilter = texture.minFilter = T.LinearFilter
  const cells = []
  if (dirty)
    normals.forEach(({ x, y, z }, i) => {
      const wave =
        0.07 * (Math.cos(15 * x + 5 * y) + Math.sin(13 * y + 7 * z) + Math.sin(21 * z - 15 * x)) +
        Math.random() * 0.1
      const stain =
        part === 'head'
          ? Math.max(y + 0.2 * x - 0.24, Math.abs(x) - 0.68, -z - 0.35)
          : part === 'body'
            ? Math.max(-z - 0.15, Math.abs(x) - 0.54, z - 0.62)
            : part === 'ear'
              ? -y + 0.24
              : part === 'foot'
                ? z + 0.18
                : -1
      if (stain + wave > 0) {
        data[4 * i] = 220 + Math.random() * 35
        cells.push(i)
      }
    })
  const initial = data.slice()
  texture.needsUpdate = true
  return {
    texture,
    cells,
    initial,
    reset(full) {
      if (full) data.set(initial)
      else data.fill(0)
      texture.needsUpdate = true
    },
    wipe(direction, foam) {
      let removed = 0
      for (const i of cells) {
        const d = normals[i].dot(direction),
          k = i * 4
        if (d < (foam ? 0.66 : 0.8)) continue
        if (data[k]) removed++
        data[k] = 0
        data[k + 1] = foam ? 240 : 0
      }
      texture.needsUpdate = true
      return removed
    },
  }
}

const vertexShader = `
  varying vec3 p, n;
  varying vec2 coord;
  void main() {
    coord = uv;
    p = normal;
    n = normalize(normalMatrix * normal);
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.);
  }`
const fragmentShader = `
  varying vec3 p,n;
  varying vec2 coord;
  uniform vec3 base, accent;
  uniform int part, pattern;
  uniform sampler2D dirt;
  uniform float fluff, warm;
  float noise(vec2 v) { return fract(52.982 * fract(dot(v,vec2(.06711,.005837)))); }
  void main(){
    vec3 N=normalize(n);
    float grain = noise(gl_FragCoord.xy)-.5;
    float wave = .018*sin(p.y*24.+p.x*8.) + .009*cos(p.z*38.) + grain*.025;
    vec3 milk = vec3(1.,.959,.876);
    vec3 c=base;
    float x=abs(p.x), y=p.y;
    if(part==1 || part==2){
      float a=-1.;
      if(pattern==2) a=max(.44-length(p-vec3(.51,.42,.71)),.56-length(p-vec3(-.72,.1,.69)));
      if(pattern==3) a=.38-length(vec3(x,y,p.z)-vec3(.47,.02,.88));
      if(pattern==4) a=min(y-.24-x*.32, .105-abs(mod(p.x+.15+.04*sin(y*8.),.30)-.15));
      if(pattern==5) a=y+.12-p.z*.7;
      if(part==2 && pattern!=0) a=max(a, -.52-p.z+.12*sin(7.*p.x));
      c=mix(c,accent,smoothstep(.01,.06,a+wave));
      float white=part==1 ? min(p.z-.12, -.18-y-x*x*.42) : p.z-.62;
      if((pattern==1||pattern==4) && part==1) white=max(white,min(.104+.123*pow(max(0.,.35-y),2.)-x,.768-y));
      c=mix(c,milk,smoothstep(-.03,.024,white+.39*wave));
      if(part==1 && p.z>.42){
        float pink=1.-smoothstep(.02,.157,length(vec2(x-.635,(y+.16)*1.75)));
        c=mix(c,vec3(1.,.54,.56),pink*.65);
      }
    }
    if(part==3){
      c=mix(c,accent,pattern==0 ? .12 : .74);
      c=mix(c, vec3(1.,.655,.61), smoothstep(.806,.897,p.z+wave)*.92);
    }
    if(part==4) c=mix(c,milk,smoothstep(.1,.24,p.z+wave));
    vec2 mask=texture2D(dirt,coord).rg;
    c=mix(c, vec3(.425,.273,.197)+grain*.083, mask.r);
    c=mix(c, vec3(.98,.995,1.), mask.g);
    float L=dot(N,normalize(vec3(-.53,.81,.62)));
    float rim=pow(max(0.,1.-abs(N.z)),2.);
    vec3 lit=c*(.824+.232*L)+vec3(.10,.065,.044)*smoothstep(.17,.95,L);
    lit+=vec3(.18,.122,.066)*rim + vec3(.096,.048,.019)*max(0.,-N.y);
    if(part==2) lit*=1.-.24*smoothstep(-.1,.72,y+p.z*.48);
    if(part==4) lit*=1.-.18*smoothstep(.05,.94,y);
    if(part==4) lit*=.76+.24*smoothstep(-1.,-.24,y);
    lit+=grain*.034+fluff*.042;
    lit=mix(lit,lit*vec3(1.,.844,.825)+vec3(.074,.042,.095)*rim,warm);
    gl_FragColor=vec4(lit,1.);
  }`

const color = (hex) => new T.Color(hex).convertLinearToSRGB()
export function furMaterial(coat, part, mask, fluff = 0) {
  const [, base, accent, pattern] = coats[coat]
  const uniforms = {
    base: color(base),
    accent: color(accent),
    pattern,
    dirt: mask.texture,
    fluff,
    warm: 0,
    part: ['tail', 'head', 'body', 'ear', 'foot'].indexOf(part),
  }
  return new T.ShaderMaterial({
    uniforms: Object.fromEntries(Object.entries(uniforms).map(([k, value]) => [k, { value }])),
    vertexShader,
    fragmentShader,
    side: fluff ? T.DoubleSide : T.FrontSide,
  })
}

// Short tapered fibres follow the surface and catch the rim light.
export function fibres(count) {
  const vertices = [],
    uv = [],
    ns = []
  for (let i = 0; i < count; i++) {
    const j = Math.floor(Math.random() * normals.length),
      n = normals[j]
    const t = new T.Vector3(Math.random() - 0.5, Math.random() - 0.5, Math.random() - 0.5)
      .cross(n)
      .normalize()
    const length = 0.012 + Math.random() * 0.034
    for (const side of [-1, 1, 0]) {
      const v = n.clone().multiplyScalar(side ? 0.996 : 1 + length)
      v.addScaledVector(t, side ? side * 0.008 : length * 0.44)
      if (!side) v.y -= 0.012
      vertices.push(...v.toArray())
      ns.push(...n.toArray())
      uv.push(((j % W) + 0.5) / W, (Math.floor(j / W) + 0.5) / H)
    }
  }
  const geo = new T.BufferGeometry()
  geo.setAttribute('position', new T.Float32BufferAttribute(vertices, 3))
  geo.setAttribute('normal', new T.Float32BufferAttribute(ns, 3))
  geo.setAttribute('uv', new T.Float32BufferAttribute(uv, 2))
  return geo
}
