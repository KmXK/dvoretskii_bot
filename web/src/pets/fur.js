import * as T from 'three'
import { MeshSurfaceSampler } from 'three/addons/math/MeshSurfaceSampler.js'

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

// A small volume per mesh follows the local surface, including folded
// paws and the two sides of an ear. Only exposed surface cells score.
export function dirt(part, dirty, skin) {
  const size = dirty ? 40 : 1
  const data = new Uint8Array(size ** 3 * 4)
  const texture = new T.Data3DTexture(data, size, size, size)
  texture.magFilter = texture.minFilter = T.LinearFilter
  const origin = new T.Vector3(),
    extent = new T.Vector3(1, 1, 1)
  const cells = new Set()
  const at = (x, y, z) => 4 * (x + size * (y + size * z))
  const grid = (v) => T.MathUtils.clamp(Math.floor(v * size), 0, size - 1)
  if (dirty) {
    skin.computeBoundingBox()
    const box = skin.boundingBox.clone().expandByScalar(0.04)
    origin.copy(box.min)
    box.getSize(extent)
    const p = new T.Vector3()
    for (let i = 0; i < skin.attributes.position.count; i++) {
      p.fromBufferAttribute(skin.attributes.position, i)
      if (skin.attributes.normal.getY(i) < -0.62 || (part === 'body' && p.y < 0.06)) continue
      p.sub(origin).divide(extent)
      cells.add(at(grid(p.x), grid(p.y), grid(p.z)))
    }
    for (let z = 0; z < size; z++)
      for (let y = 0; y < size; y++)
        for (let x = 0; x < size; x++) {
          const i = at(x, y, z)
          const wave =
            0.048 * Math.sin(0.63 * x + 0.52 * y) +
            0.027 * Math.cos(y * 1.53 - z * 0.75) +
            0.023 * Math.sin(z * 0.77 - x * 0.85)
          const face = part === 'head' && z / size > 0.69 + wave && y / size < 0.66 + wave
          if (face || part === 'tail') {
            // The muzzle starts damp, so brushing it reveals the dry coat.
            if (face) {
              data[i + 3] = 192
              continue
            }
            cells.delete(i)
            continue
          }
          data[i] = 226 + Math.random() * 29
        }
  }
  const initial = data.slice()
  texture.needsUpdate = true
  let brushed = false
  let rinsing = false
  return {
    texture,
    origin,
    extent,
    total: cells.size,
    reset(full) {
      brushed = rinsing = false
      if (full) data.set(initial)
      else data.fill(0)
      texture.needsUpdate = true
    },
    lather() {
      // Cover stray specks once every side has been soaped.
      for (let i = 0; i < data.length; i += 4) if (data[i]) data[i + 1] = 255
      texture.needsUpdate = true
    },
    rinse() {
      // Rinsing the last dirt wets only the patches not combed earlier.
      for (let i = 0; i < data.length; i += 4) {
        if (data[i + 2] < 128) data[i + 3] = Math.max(data[i + 3], data[i] * 0.93)
      }
      texture.needsUpdate = true
      rinsing = true
    },
    fade(dt) {
      if (!dt || !rinsing) return
      rinsing = false
      const delta = Math.ceil(dt * 430)
      for (let i = 0; i < data.length; i += 4) {
        if (!data[i] && !data[i + 1]) continue
        data[i] = Math.max(0, data[i] - delta)
        data[i + 1] = Math.max(0, data[i + 1] - delta)
        rinsing ||= data[i] > 0 || data[i + 1] > 0
      }
      texture.needsUpdate = true
    },
    get brushedSurface() {
      return brushed
    },
    stroke(point, radius, tool) {
      brushed = false
      const center = point.clone().sub(origin).divide(extent)
      const reach = new T.Vector3(radius, radius, radius).divide(extent)
      const lo = center.clone().sub(reach),
        hi = center.clone().add(reach)
      if (lo.x > 1 || lo.y > 1 || lo.z > 1 || hi.x < 0 || hi.y < 0 || hi.z < 0) return 0
      const brush = tool === 'brush',
        foam = tool === 'foam'
      let count = 0,
        touched = false
      for (let z = grid(lo.z); z <= grid(hi.z); z++) {
        const dz = ((z + 0.5) / size - center.z) / reach.z
        for (let y = grid(lo.y); y <= grid(hi.y); y++) {
          const dy = ((y + 0.5) / size - center.y) / reach.y
          for (let x = grid(lo.x); x <= grid(hi.x); x++) {
            const dx = ((x + 0.5) / size - center.x) / reach.x
            const d = dx * dx + dy * dy + dz * dz
            if (d >= 1) continue
            const i = at(x, y, z)
            const strength = brush ? 1 - d : Math.min(1, (1 - d) * 2.65)
            if (brush) {
              if (data[i] > 72 || data[i + 1] > 72) continue
              brushed ||= cells.has(i)
              if (cells.has(i) && data[i + 2] < 128 && strength * 255 >= 128) count++
              // Feather the fringe without progressively erasing a stationary mark.
              const residue = 255 * (1 - T.MathUtils.smoothstep(strength, 0, 0.5))
              data[i + 1] = Math.min(data[i + 1], residue)
              data[i + 3] = Math.min(data[i + 3], residue)
              data[i + 2] = Math.max(data[i + 2], 255 * strength)
            } else if (foam) {
              if (!data[i] || data[i + 2] >= 128) continue
              if (data[i + 1] < 180 && 255 * strength >= 180 && cells.has(i)) count++
              data[i + 1] = Math.max(data[i + 1], 255 * strength)
            } else {
              if (!data[i + 1] || data[i + 2] >= 128) continue
              const residue = 255 * (1 - strength)
              if (data[i + 1] > 72 && residue < 73 && cells.has(i)) count++
              data[i + 3] = Math.max(data[i + 3], (1 - d) ** 0.72 * 255)
              data[i] = Math.min(data[i], residue)
              data[i + 1] = Math.min(data[i + 1], residue)
            }
            touched = true
          }
        }
      }
      if (touched) texture.needsUpdate = true
      return count
    },
  }
}

const vertexShader = `
  varying vec2 coord;
  varying float pressure;
  varying vec3 n,p;
  uniform float time,stepSize,liftPhase,secret,turn,sniff,curl,feeding;
  uniform int kind,part;
  uniform vec4 contact;
  #ifdef SUDS
    uniform highp sampler3D dirt;
    uniform vec3 origin,extent;
    attribute vec4 anchor;
    attribute vec3 outward;
    varying float density;
  #endif
  void main(){
    #ifdef SUDS
      p=anchor.xyz;
      coord=position.xy;
      vec3 direction=outward;
    #else
      p=position;
      coord=uv;
      vec3 direction=normal;
    #endif
    n=normalize(normalMatrix*direction);
    vec3 v=p;
    if(part==1 && kind==0){
      // The texture stays in rest space as the nose and whisker pads twitch.
      vec2 d=(p.xy+vec2(0.,.29))*vec2(5.,8.);
      float nose=exp(-dot(d,d))*smoothstep(.42,.64,p.z);
      v.y+=.018*nose*sniff;
      v.z+=.011*nose*sniff;
      v.x+=.048*p.x*nose*sniff;
    }
    if(part==3 && curl!=0.){
      float tip=smoothstep(.55,1.25,-p.y);
      v.x+=(.069*tip+.26*tip*(p.x-.49))*curl;
      v.y+=.162*tip*tip*curl;
    }
    if(part==2){
      // Follow the lowering head through the shoulders, keeping the paws planted.
      if(feeding>0.){
        float neck=feeding*smoothstep(.38,1.82,p.y)*smoothstep(-.65,.62,p.z);
        v.z+=neck*(kind==0?.42:.28);
        v.y-=neck*(kind==0?.09:kind==1?.36:.5);
      }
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
    // Press into the coat without moving the rest-space coordinates of the dirt.
    pressure=0.;
    if(contact.w>0.){
      vec3 delta=(modelMatrix*vec4(v,1.)).xyz-contact.xyz;
      pressure=1.-smoothstep(.0,contact.w*contact.w,dot(delta,delta));
      v-=direction*(part==1?.018:.034)*pressure;
    }
    #ifdef SUDS
      // The centre bends with the same ear, paw or tuft as the fur beneath.
      float layer=texture(dirt,(p-origin)/extent).g;
      density=smoothstep(.04,.77,layer)*(1.-.72*pressure);
      float r=anchor.w*density;
      vec4 center=modelViewMatrix*vec4(v+direction*(.014+r*.54),1.);
      center.xy+=coord*r;
      gl_Position=projectionMatrix*center;
    #else
      gl_Position=projectionMatrix*modelViewMatrix*vec4(v,1.);
    #endif
  }`

// A single batch of camera-facing bubbles per body part. Sample once and
// let the wash mask grow or shrink each one, including during the rinse.
export function addSuds(mesh) {
  const sampler = new MeshSurfaceSampler(mesh).build()
  const count = Math.ceil(sampler.distribution.at(-1) * 335)
  const anchor = new Float32Array(count * 4),
    outward = new Float32Array(count * 3)
  const point = new T.Vector3(),
    axis = new T.Vector3()
  for (let i = 0; i < count; i++) {
    sampler.sample(point, axis)
    const cluster = 0.5 + 0.5 * Math.sin(13 * point.x + 5 * point.z) * Math.cos(14 * point.y - 8 * point.z)
    point.toArray(anchor, i * 4)
    anchor[i * 4 + 3] = (0.011 + 0.043 * Math.random() ** 2) * (0.68 + 0.73 * cluster)
    axis.toArray(outward, i * 3)
  }
  const quad = new T.PlaneGeometry(2, 2)
  const geo = new T.InstancedBufferGeometry()
  geo.setIndex(quad.index)
  geo.setAttribute('position', quad.attributes.position)
  geo.setAttribute('anchor', new T.InstancedBufferAttribute(anchor, 4))
  geo.setAttribute('outward', new T.InstancedBufferAttribute(outward, 3))
  geo.instanceCount = count
  if (!mesh.geometry.boundingSphere) mesh.geometry.computeBoundingSphere()
  geo.boundingSphere = mesh.geometry.boundingSphere.clone()
  geo.boundingSphere.radius += 0.2
  const material = new T.ShaderMaterial({
    defines: { SUDS: 1 },
    // The quads always face the camera, even on a mirrored ear where
    // Three.js reverses the winding order of the parent mesh.
    side: T.DoubleSide,
    forceSinglePass: true,
    uniforms: mesh.material.uniforms,
    vertexShader,
    transparent: true,
    depthWrite: false,
    fragmentShader: `
      varying vec2 coord;
      varying vec3 n;
      varying float density;
      uniform vec3 foamColor;
      void main(){
        float d=dot(coord,coord);
        if(d>1.) discard;
        vec3 bubble=vec3(coord,sqrt(1.-d));
        float shine=pow(max(0.,dot(bubble,vec3(-.38,.54,.75))),28.);
        float rim=smoothstep(.42,.95,d);
        vec3 colour=mix(vec3(.94,.97,1.),foamColor,.16);
        colour*=.93+.09*coord.y+.07*n.y-.08*rim;
        colour+=.14*rim+shine*.34;
        float alpha=(.42+.36*rim+shine*.54)*density*(1.-smoothstep(.85,1.,d));
        gl_FragColor=vec4(colour,alpha);
      }`,
  })
  const bubbles = new T.Mesh(geo, material)
  mesh.add(bubbles)
  return bubbles
}

const fragmentShader = `
  varying vec3 n,p;
  varying vec2 coord;
  varying float pressure;
  uniform vec3 base,accent,daylight,foamColor;
  uniform int part,pattern,kind;
  uniform float warm,fluff,lids,finish;
  uniform bool pointed;
  uniform highp sampler3D dirt;
  uniform vec3 origin,extent;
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
    float key=dot(N,daylight);
    float L=.74*key+.26*dot(N,vec3(-.41,.84,.35));
    float rim=pow(clamp(1.-abs(N.z),0.,1.),2.5);
    float a=coord.x*6.283185;
    float u=cos(a)*(.65+.35*sin(coord.y*3.14159));
    vec2 strand=vec2(u+.034*sin(9.*coord.y+4.*u),coord.y);
    if(part==2){
      // Fan out from the spine, turn down the chest and follow the forelegs.
      float front=smoothstep(-.1,.95,z);
      float side=1.-front;
      strand=vec2(mix(z*.61-.39*y,x+.22*z,front)+.15*x*side,y*.84+.32*z);
      strand.x+=.032*sin(6.*z+5.*y)+.027*sin(6.*p.x-3.*y);
    }
    if(part==3)strand=vec2(z+.24*p.x+.018*sin(y*5.),y*.56);
    float tuft=noise(strand*vec2(22.,14.))-.5;
    strand.x+=.014*tuft;
    float nap=(noise(strand*vec2(155.,45.))-.5)*.058+(noise(strand*vec2(248.,71.))-.5)*.042;
    if(part==1 && kind==0){
      // Crossfade the two growth directions without folding the coordinates.
      vec2 pad=vec2(y-.28*x+.09*z+.016*tuft,x+.23*z);
      float fan=(noise(pad*vec2(156.,51.))-.5)*.064;
      nap=mix(nap,fan,smoothstep(.01,.38,-y)*smoothstep(.085,.29,x));
    }
    float grain=(hash(floor((p.xy+p.z*.38)*261.))-.5)*.017;
    float wave=.02*sin(18.*y+6.*z)+.015*cos(27.*x-4.*y)+nap;
    vec3 cream=kind==0?vec3(1.,.853,.657):vec3(1.,.876,.716);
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
      if(kind==2){
        float pads=spot(vec2((x-.149)*4.3,(y+.282)*6.7))*smoothstep(.431,.63,z);
        c=mix(c,cream,.52*pads);
        occlusion-=.135*spot(vec2(x*8.,(y+.207)*18.))*smoothstep(.42,.64,z);
      }
      float eyeX=kind==0?.399:kind==1?.322:.318;
      float eyeY=y-(kind==0?.077:kind==1?.008:-.04)-(x-eyeX)*(kind==0?.55:.18);
      float socket=spot(vec2((x-eyeX)*7.,eyeY*8.))*smoothstep(.15,.295,z);
      occlusion-=.205*socket+.12*smoothstep(.437,.62,x);
      occlusion-=.17*spot(vec2(p.x*19.,(y+(kind==0?.365:.406))*11.))*smoothstep(.46,.79,z);
      if(kind==0){
        occlusion-=.09*spot(vec2((x-.517)*9.,(z-.105)*4.));
        occlusion-=.127*spot(vec2((x-.408)*8.,(y-.099)*14.))*smoothstep(.2,.3,z);
        // A short soft crease and a pale lower lid emerge when the eyes close.
        float lid=eyeY-.022-abs(x-.39)*.2;
        float falloff=smoothstep(.21,.41,z)*spot(vec2((x-.394)*11.,0.));
        occlusion+=falloff*lids*(.23*exp(-180.*lid*lid)-.29*exp(-2900.*(lid-.024)*(lid-.024)));
        c=mix(c,cream,.47*falloff*exp(-140.*(eyeY+.087)*(eyeY+.087)));
        c=mix(c,cream,.27*falloff*spot(vec2((x-.378)*6.,(eyeY-.159)*8.)));
        float face=smoothstep(.495,.63,z);
        float philtrum=spot(vec2(x*61.,(y+.305)*27.));
        float wing=(y+.258-x*.612);
        float nostril=spot(vec2((x-.064)*12.,wing*56.));
        float nose=spot(vec2(x*10.,(y+.258)*19.));
        c=mix(c,vec3(.42,.176,.119),face*clamp(nostril*.65+philtrum*.6+.32*nose,0.,1.));
        occlusion-=.11*face*spot(vec2((x-.046)*14.,wing*24.));
        c+=face*vec3(.143,.118,.074)*spot(vec2((x-.097)*47.,(wing-.009)*116.));
        float jaw=y+.416+.047*sin(min(3.14,x*7.6));
        occlusion-=.161*face*spot(vec2((x-.184)*5.1,jaw*21.));
        c+=face*.084*spot(vec2((x-.184)*7.3,(y+.337)*9.));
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
      occlusion-=(kind==0?.161:.237)*smoothstep(.19,.9,z)*smoothstep(.73,1.33,y);
      occlusion-=(kind==0?.15:.21)*(1.-smoothstep(.054,.42,y));
      occlusion-=.104*spot(vec2((z-.53)*3.3,(y-.843)*2.65));
      c=mix(c,cream,(pattern==1||pattern==4?.91:(kind==0?.29:.39))*(1.-smoothstep(.09,.26,y)));
      occlusion-=.15*(1.-smoothstep(.015,.083,y));
      if(kind==0){
        // Warm light reflected from the rug onto the underside of each foot.
        c=mix(c,vec3(1.,.769,.495),.36*(1.-smoothstep(.085,.37,y))*step(.15,base.r-base.b));
        // Contact shadow below the chin and warm pale socks.
        occlusion-=.24*spot(vec2(x*1.78,(y-.885)*6.))*smoothstep(.66,.93,z);
        c=mix(c,cream,.22*(1.-smoothstep(.14,.41,y)));
        occlusion-=.16*spot(vec2((abs(x-.292)-.072)*76.,(y-.147)*11.))*smoothstep(.89,1.08,z);
        float digits=spot(vec2((abs(x-.672)-.062)*74.,(y-.14)*12.));
        occlusion-=.23*digits*spot(vec2((z+.01)*10.,0.));
        float haunch=smoothstep(.43,.75,x);
        float thigh=spot(vec2((z+.623)*2.66,(y-.62)*2.74));
        float crease=z+.132+1.44*(y-.463)*(y-.463);
        float fold=spot(vec2(crease*7.,(y-.535)*2.8));
        occlusion+=haunch*(.093*thigh-.19*fold);
        occlusion-=.108*spot(vec2((z+.54)*3.,(y-.265)*12.))*haunch;
        c=mix(c,cream,.21*spot(vec2((z+.47)*2.33,(y-.116)*6.))*smoothstep(.39,.57,x));
      }
      float toe=abs(x-(kind==0?.292:kind==1?.36:.277));
      float cleft=spot(vec2((toe-(kind==2?.048:.071))*65.,(y-.087)*13.));
      occlusion-=.13*cleft*smoothstep(kind==0?.98:.52,kind==0?1.13:.64,z);
    }
    if(part==3){
      c=mix(c,accent,pattern==0?(kind==0?.30:.48):.67);
      if(pointed)c=mix(c,vec3(.93,.622,.527),.81*smoothstep(.851,.958,sin(a)+wave)*smoothstep(-.105,.18,y));
      occlusion-=.13*smoothstep(.38,1.23,-y);
      if(kind==0&&!pointed)occlusion-=.095*smoothstep(.06,.81,-y)+.1*rim;
    }
    vec4 mask=texture(dirt,(p-origin)/extent)*(1.-finish);
    float soil=smoothstep(.18,.79,mask.r+.48*(noise(strand*32.)-.5)+.2*(noise(strand*73.)-.5));
    vec2 crumb=vec2(p.x+p.z*.67,p.y-.33*p.z);
    float clods=noise(crumb*18.)*.072+noise(crumb*43.)*.044;
    c=mix(c,vec3(.299,.198,.135)+clods,soil);
    if(mask.g>0.){
      float froth=noise(crumb*8.)*.55+noise(crumb*31.)*.28+noise(crumb*86.)*.17;
      vec3 foam=mix(vec3(.94,.974,1.),foamColor,.24);
      float edge=smoothstep(.12,.94,mask.g+.39*(froth-.5));
      c=mix(c,foam*(.825+.25*froth),edge);
    }
    float wet=smoothstep(.04,.77,mask.a)*(1.-soil)*(1.-mask.g);
    c*=1.-wet*(.335+.049*noise(strand*vec2(57.,9.)));
    float silk=mask.b*(1.-soil)*(1.-wet);
    c+=silk*(vec3(.038,.024,.009)+.044*noise(strand*vec2(119.,11.)));
    vec3 lit=c*(.858+.197*L)+vec3(.068,.056,.037)*smoothstep(.33,1.,L);
    lit+=vec3(.107,.067,.039)*max(0.,-N.y)+vec3(.068,.051,.035)*rim;
    lit*=mix(occlusion,1.,soil*.52);
    if(part==1&&kind==0)lit+=vec3(.045,.018,.009)*spot(vec2(p.x*3.,(y-.33)*3.));
    // Warm back-scatter on the silhouette and variation along the coat.
    float soft=noise(strand*vec2(34.,12.))-.5;
    if(kind==0){
      float down=noise((p.xy+.47*p.z)*vec2(23.,17.)+tuft*.4)-.5;
      nap=nap*.49+down*.049;
    }
    lit+=(nap+grain+fluff*.017+.018*soft+.023*tuft)*(1.-.7*soil);
    lit+=vec3(.11,.076,.045)*rim*smoothstep(-.4,.74,N.y);
    if(part==1&&kind!=0)lit+=vec3(.026,.013,.005)*spot(vec2((x-.3)*4.,(y+.19)*6.));
    lit=mix(lit,lit*vec3(1.,.875,.865)+vec3(.061,.039,.08)*rim,warm);
    if(kind==0){
      // Soft light caught at grazing angles, with warm bounce from the rug.
      float sheen=pow(max(0.,dot(N,normalize(daylight+vec3(0.,0.,1.4)))),6.);
      float dry=(1.-wet)*(1.-soil);
      lit+=dry*vec3(.052,.04,.027)*(sheen+rim*max(0.,key));
      lit+=vec3(.04,.023,.006)*max(0.,-N.y);
      if(part==1)lit-=vec3(.009,.018,.015)*spot(vec2(x*2.,(y-.27)*5.))*dry;
      lit-=vec3(.066,.054,.03)*rim*(1.-max(0.,key));
    }
    // Keep detail on pale fur at the sunlit edges.
    float excess=max(0.,max(lit.r,max(lit.g,lit.b))-.87);
    lit*=1.-.77*excess/(1.+excess);
    gl_FragColor=vec4(lit*(1.-.27*pressure),1.);
  }`

const color = (hex) => new T.Color(hex).convertLinearToSRGB()
export function furMaterial(pet, part, mask, fluff = 0) {
  const caramel = pet.kind === 0 && pet.coat === 0
  const [, base, accent, pattern] = coats[pet.coat]
  const uniforms = {
    contact: new T.Vector4(0, 0, 0, 0),
    daylight: new T.Vector3(-0.51, 0.827, 0.372).normalize(),
    base: color(caramel ? '#c27b40' : base),
    accent: color(caramel ? '#964521' : accent),
    pattern: caramel ? 0 : pattern,
    kind: pet.kind,
    pointed: pet.kind === 2 ? !pet.ears : !!pet.ears,
    dirt: mask.texture,
    foamColor: color('#b8e4fa'),
    origin: mask.origin,
    extent: mask.extent,
    fluff,
    sniff: 0,
    lids: 0,
    finish: 0,
    curl: 0,
    time: 0,
    feeding: 0,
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
export const grades = ['Обычный', 'Необычный', 'Редкий', 'Сказочный']
export function rarity(tiers, coat) {
  return grades[tiers.findIndex(([, count]) => (coat -= count) < 0)]
}
