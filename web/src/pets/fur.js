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
            ? Math.max(-z - 0.24, Math.abs(x) - 0.58, z - 0.53, -y - 0.65)
            : part === 'ear'
              ? -y + 0.24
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

export function direction(uv) {
  const phi = 2 * Math.PI * uv.x,
    theta = Math.PI * (1 - uv.y)
  return new T.Vector3(-Math.cos(phi) * Math.sin(theta), Math.cos(theta), Math.sin(phi) * Math.sin(theta))
}

const vertexShader = `
  varying vec2 coord;
  varying vec3 n,p;
  uniform float time,stepSize,liftPhase,secret,turn;
  uniform int kind,part;
  void main(){
    p=position;
    coord=uv;
    n=normalize(normalMatrix*normal);
    vec3 v=p;
    if(part==2){
      float leg=1.-smoothstep(.1,kind==0?.45:.76,p.y);
      float front=smoothstep(-.19,.19,p.z)*2.-1.;
      float side=smoothstep(-.14,.14,p.x)*2.-1.;
      float diagonal=front*side;
      float stride=stepSize*(kind==0?front:diagonal);
      v.z+=.193*stride*leg;
      v.y+=.138*max(0.,kind==0?stride:diagonal*liftPhase)*leg;
      // Take short alternating steps when pivoting on the spot.
      float pivot=turn*.024*sin(12.*time);
      v.x-=pivot*side*leg;
      v.y+=max(0.,pivot*diagonal)*leg;
      float paw=leg*smoothstep(.15,.43,p.z)*secret;
      if(kind==1){
        float lift=paw*smoothstep(.08,.27,p.x);
        v.y+=.235*lift;
        v.z+=.14*lift;
        v.x+=.246*sin(time*6.)*smoothstep(1.015,1.42,-p.z)*smoothstep(.31,.67,p.y);
      }
      if(kind==2){
        v.y+=.05*paw*(1.+sign(p.x)*sin(10.*time));
        v.x+=.117*sin(time*2.15)*smoothstep(.98,1.53,-p.z);
      }
    }
    gl_Position=projectionMatrix*modelViewMatrix*vec4(v,1.);
  }`

const fragmentShader = `
  varying vec3 n,p;
  varying vec2 coord;
  uniform vec3 base,accent;
  uniform int part,pattern,kind;
  uniform float warm,fluff;
  uniform bool pointed;
  uniform sampler2D dirt;
  float hash(vec2 p){
    vec3 p3=fract(p.xyx*.1031);
    p3+=dot(p3,p3.yzx+33.33);
    return fract((p3.x+p3.y)*p3.z);
  }
  float noise(vec2 p){
    vec2 i=floor(p),f=fract(p);
    f=f*f*(3.-2.*f);
    return mix(mix(hash(i),hash(i+vec2(1.,0.)),f.x),mix(hash(i+vec2(0.,1.)),hash(i+1.),f.x),f.y);
  }
  float spot(vec2 v){return exp(-dot(v,v));}
  void main(){
    float x=abs(p.x), y=p.y,z=p.z;
    vec3 N=normalize(n);
    float L=dot(N,normalize(vec3(-.51,.827,.372)));
    float rim=pow(clamp(1.-abs(N.z),0.,1.),2.5);
    float a=coord.x*6.283185;
    float u=cos(a)*(.65+.35*sin(coord.y*3.14159));
    vec2 strand=vec2(u+.034*sin(9.*coord.y+4.*u),coord.y);
    if(part==2)strand=vec2(y*.92+.27*p.x+.071*sin(z*5.+y*4.),z*.51);
    float nap=(noise(strand*vec2(136.,49.))-.5)*.045+(noise(strand*vec2(263.,97.))-.5)*.034;
    float grain=(hash(floor((p.xy+p.z*.38)*261.))-.5)*.017;
    float wave=.02*sin(18.*y+6.*z)+.015*cos(27.*x-4.*y)+nap;
    vec3 cream=vec3(1.,.876,.716);
    vec3 c=base;
    float occlusion=1.;
    if(part==1){
      float cheek=spot(vec2((x-.386)*3.76,(y+.241)*5.7))*smoothstep(.1,.35,z);
      float muzzle=smoothstep(.22,.71,z)*smoothstep(.09,.49,-y);
      float bridge=spot(vec2(7.*p.x,(y+.162)*7.))*smoothstep(.42,.64,z);
      if(pattern==1||pattern==4){
        float bib=max(-y-.282-.524*x,.115-x-.074*y);
        c=mix(c,cream,smoothstep(-.04,.04,bib+wave)*smoothstep(.19,.42,z));
      }
      if(pattern==2)c=mix(c,accent,1.-smoothstep(.26,.39,length(p-vec3(-.417,.12,.366))+wave));
      if(pattern==3)c=mix(c,accent,1.-smoothstep(.16,.33,length(vec3(x,y,z)-vec3(.397,.032,.475))+wave));
      if(pattern==4){
        float stripes=sin((x+.056*sin(8.*y))*41.)+wave;
        c=mix(c,accent,smoothstep(.25,.76,stripes)*smoothstep(.13,.41,y+x*.084));
      }
      if(pattern==5)c=mix(c,accent,smoothstep(.18,.31,y+wave-.19*z));
      c=mix(c,cream,(kind==0?.58:1.)*clamp(.27*cheek+.31*muzzle+.1*bridge,0.,.86));
      float eyeX=kind==0?.399:kind==1?.322:.303;
      float eyeY=y-(kind==0?.077:.008)-(x-eyeX)*(kind==0?.55:.18);
      float socket=spot(vec2((x-eyeX)*7.,eyeY*8.))*smoothstep(.15,.295,z);
      occlusion-=.28*socket+.12*smoothstep(.437,.62,x);
      occlusion-=.17*spot(vec2(p.x*19.,(y+.406)*11.))*smoothstep(.46,.79,z);
      if(kind==0){
        occlusion-=.09*spot(vec2((x-.517)*9.,(z-.105)*4.));
        occlusion-=.092*spot(vec2((x-.408)*8.,(y-.099)*14.))*smoothstep(.2,.3,z);
        float face=smoothstep(.57,.694,z);
        float philtrum=spot(vec2(x*68.,(y+.365)*15.));
        float wing=(y+.302-x*.475);
        float nostril=spot(vec2((x-.057)*12.,wing*77.));
        float nose=spot(vec2(x*10.,(y+.294)*19.));
        c=mix(c,vec3(.385,.182,.123),face*clamp(nostril*.72+philtrum*.63+.29*nose,0.,1.));
        occlusion-=.13*face*spot(vec2((x-.046)*14.,wing*24.));
        c+=face*.079*spot(vec2((x-.171)*6.8,(y+.337)*7.));
      }
    }
    if(part==2){
      if(pattern==2||pattern==5)c=mix(c,accent,smoothstep(.04,.2,-z-.074+wave+.31*y));
      if(pattern==4){
        float tabby=sin(21.*z+5.*y+.81*sin(7.*y+4.*z)+wave);
        c=mix(c,accent,smoothstep(.42,.93,tabby)*smoothstep(.57,1.23,y)*(1.-smoothstep(.46,.93,z)));
      }
      float chest=smoothstep(.38,.835,z)*(1.-smoothstep(.155,.435,x))*(1.-smoothstep(1.09,1.62,y));
      c=mix(c,cream,chest*(pattern==1||pattern==4?.91:.335));
      c=mix(c,cream,.19*(1.-smoothstep(.11,.76,y)));
      occlusion-=.237*smoothstep(.19,.9,z)*smoothstep(.73,1.33,y);
      occlusion-=.21*(1.-smoothstep(.054,.42,y));
      occlusion-=.104*spot(vec2((z-.53)*3.3,(y-.843)*2.65));
      c=mix(c,cream,(pattern==1||pattern==4?.91:.39)*(1.-smoothstep(.09,.26,y)));
      occlusion-=.15*(1.-smoothstep(.015,.083,y));
      float toe=abs(x-(kind==0?.306:kind==1?.36:.277));
      float cleft=spot(vec2((toe-(kind==2?.048:.071))*65.,(y-.087)*13.));
      occlusion-=.13*cleft*smoothstep(kind==0?.98:.52,kind==0?1.13:.64,z);
    }
    if(part==3){
      c=mix(c,accent,pattern==0?.48:.67);
      if(pointed)c=mix(c,vec3(.93,.622,.527),.81*smoothstep(.851,.958,sin(a)+wave)*smoothstep(-.105,.18,y));
      occlusion-=.13*smoothstep(.38,1.23,-y);
    }
    // Reproject from rest position so a brush crosses folded legs and the UV seam.
    vec2 sampleUv=part==2?vec2(fract(atan(p.z,-p.x)/6.283185),clamp(y/1.8,0.,1.)):coord;
    vec2 mask=texture2D(dirt,sampleUv).rg;
    c=mix(c,vec3(.365,.254,.178)+noise(strand*19.)*.052,mask.r);
    c=mix(c,vec3(.98,.995,1.),mask.g);
    vec3 lit=c*(.858+.197*L)+vec3(.068,.056,.037)*smoothstep(.33,1.,L);
    lit+=vec3(.107,.067,.039)*max(0.,-N.y)+vec3(.068,.051,.035)*rim;
    lit*=occlusion;
    if(part==1&&kind==0)lit+=vec3(.045,.018,.009)*spot(vec2(p.x*3.,(y-.33)*3.));
    // Warm back-scatter on the silhouette and variation along the coat.
    float soft=noise(strand*vec2(34.,12.))-.5;
    lit+=nap+grain+fluff*.022+.036*soft;
    lit+=vec3(.11,.076,.045)*rim*smoothstep(-.4,.74,N.y);
    if(part==1&&kind!=0)lit+=vec3(.026,.013,.005)*spot(vec2((x-.3)*4.,(y+.19)*6.));
    lit=mix(lit,lit*vec3(1.,.875,.865)+vec3(.061,.039,.08)*rim,warm);
    gl_FragColor=vec4(lit,1.);
  }`

const color = (hex) => new T.Color(hex).convertLinearToSRGB()
export function furMaterial(pet, part, mask, fluff = 0) {
  const caramel = pet.kind === 0 && pet.coat === 0
  const [, base, accent, pattern] = coats[pet.coat]
  const uniforms = {
    base: color(caramel ? '#ca8044' : base),
    accent: color(caramel ? '#964521' : accent),
    pattern: caramel ? 0 : pattern,
    kind: pet.kind,
    pointed: pet.kind === 2 ? !pet.ears : !!pet.ears,
    dirt: mask.texture,
    fluff,
    time: 0,
    stepSize: 0,
    liftPhase: 0,
    secret: 0,
    turn: 0,
    warm: 0,
    part: ['tail', 'head', 'body', 'ear'].indexOf(part),
  }
  return new T.ShaderMaterial({
    uniforms: Object.fromEntries(Object.entries(uniforms).map(([k, value]) => [k, { value }])),
    vertexShader,
    fragmentShader,
    side: fluff ? T.DoubleSide : T.FrontSide,
  })
}

// Grow a tapered tuft at a random barycentric point of each surface triangle.
// The tip follows the coat instead of sticking straight out from the skin.
export function fibres(geo, part) {
  const { position, normal, uv } = geo.attributes,
    idx = geo.index
  const vertices = [],
    tex = [],
    ns = []
  const a = new T.Vector3(),
    b = a.clone(),
    c = a.clone(),
    n = a.clone(),
    p = a.clone(),
    tangent = a.clone(),
    side = a.clone()
  const direction = part === 'body' ? new T.Vector3(0, -0.55, -1) : new T.Vector3(0, -1, -0.38)
  let seed = 2137
  function random() {
    seed = Math.imul(seed, 16807) >>> 0
    return seed / 4294967296
  }
  for (let i = 0; i < idx.count; i += 3) {
    const j = idx.getX(i),
      k = idx.getX(i + 1),
      l = idx.getX(i + 2)
    a.fromBufferAttribute(position, j)
    b.fromBufferAttribute(position, k).sub(a)
    c.fromBufferAttribute(position, l).sub(a)
    const area = side.crossVectors(b, c).length() * 0.5
    const count = Math.floor(area * 2750 + random())
    for (let q = 0; q < count; q++) {
      const r = Math.sqrt(random()),
        s = r * random(),
        t = r - s
      p.copy(a).addScaledVector(b, s).addScaledVector(c, t)
      n.fromBufferAttribute(normal, j).multiplyScalar(1 - r)
      n.addScaledVector(side.fromBufferAttribute(normal, k), s)
      n.addScaledVector(side.fromBufferAttribute(normal, l), t).normalize()
      tangent.copy(direction).addScaledVector(n, -direction.dot(n)).normalize()
      side.crossVectors(n, tangent)
      const u = uv ? uv.getX(j) * (1 - r) + uv.getX(k) * s + uv.getX(l) * t : 0
      const v = uv ? uv.getY(j) * (1 - r) + uv.getY(k) * s + uv.getY(l) * t : 0
      const length =
        (0.012 + 0.022 * random()) *
        (part === 'body' && p.y < 0.24 ? 0.46 : part === 'head' && p.z > 0.27 ? 0.55 : 1)
      const sway = length * (random() - 0.5)
      for (const sign of [-1, 1, 0]) {
        const point = new T.Vector3().copy(p).addScaledVector(n, sign ? -0.001 : length * 0.54)
        point.addScaledVector(side, sign ? sign * 0.004 : sway)
        if (!sign) point.addScaledVector(tangent, length)
        vertices.push(point.x, point.y, point.z)
        ns.push(n.x, n.y, n.z)
        tex.push(u, v)
      }
    }
  }
  const hairs = new T.BufferGeometry()
  hairs.setAttribute('position', new T.Float32BufferAttribute(vertices, 3))
  hairs.setAttribute('normal', new T.Float32BufferAttribute(ns, 3))
  hairs.setAttribute('uv', new T.Float32BufferAttribute(tex, 2))
  return hairs
}
