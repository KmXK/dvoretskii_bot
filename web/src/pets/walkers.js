import * as T from 'three'
import { coats } from './fur'
import modelsUrl from './walkers.glb?url'

let library
export function loadWalkers() {
  library ??= import('three/addons/loaders/GLTFLoader.js').then(async ({ GLTFLoader }) => {
    const { scene } = await new GLTFLoader().loadAsync(modelsUrl)
    return [0, 1, 2].map((i) => scene.getObjectByName('Pet' + i))
  })
  return library
}

// One lightly animated, textured mesh per walker. Limbs move in diagonal
// pairs for walking cats and dogs, and in phase for the rabbit's hop.
export function walker(parent, source, pet) {
  const root = new T.Group()
  parent.add(root)
  const [, base, accent, pattern] = coats[pet.coat]
  const tint = (hex) => new T.Color(hex).convertLinearToSRGB()
  const uniforms = {
    base: { value: tint(pet.kind === 0 && !pet.coat ? '#cd874e' : base) },
    accent: { value: tint(accent) },
    pattern: { value: pet.kind === 0 && !pet.coat ? 0 : pattern },
    kind: { value: pet.kind },
    stepSize: { value: 0 },
    time: { value: 0 },
    albedo: { value: source.material.map },
  }
  const mat = new T.ShaderMaterial({
    uniforms,
    vertexShader: `
    varying vec2 coord;
    varying vec3 n,p;
    uniform int kind;
    uniform float stepSize,time;
    void main(){
      p=position;
      coord=uv;
      n=normalize(normalMatrix*normal);
      vec3 v=p;
      float leg=1.-smoothstep(.06,.68,p.y);
      float stride=stepSize*(smoothstep(-.21,.21,p.z)*2.-1.)*(kind==0?1.:smoothstep(-.16,.16,p.x)*2.-1.);
      v.z+=.24*leg*stride;
      v.y+=.124*leg*max(0.,stride)+abs(stepSize)*(kind==0?.182:.051);
      v.x+=.052*sin(time*1.75)*smoothstep(1.05,2.1,p.y);
      v.y+=.023*sin(time*2.7)*smoothstep(.5,1.6,p.y);
      gl_Position=projectionMatrix*modelViewMatrix*vec4(v,1.);
    }`,
    fragmentShader: `
    varying vec2 coord;
    varying vec3 n,p;
    uniform sampler2D albedo;
    uniform int kind,pattern;
    uniform vec3 base,accent;
    void main(){
      vec3 raw=pow(texture2D(albedo,coord).rgb,vec3(.4545));
      float l=dot(raw,vec3(.299,.587,.114));
      float a=0.;
      if(pattern==2)a=1.-smoothstep(.24,.42,length(p-vec3(-.39,1.67,.88)));
      if(pattern==3)a=1.-smoothstep(.23,.44,length(vec3(abs(p.x),p.y,p.z)-vec3(.34,1.68,.936)));
      if(pattern==4)a=smoothstep(.15,.83,sin(24.*p.z+15.*abs(p.x)))*smoothstep(.7,1.7,p.y);
      if(pattern==5)a=smoothstep(-.4,.15,-p.z);
      vec3 c=mix(base,accent,a);
      if(pattern==1||pattern==4)c=mix(c,vec3(1.,.945,.84),max(1.-smoothstep(.08,.14,p.y),
        (1.-smoothstep(.084,.134,abs(p.x)))*smoothstep(.57,.98,p.z)));
      c*=.632+l*.49;
      c=mix(raw,c,smoothstep(.12,.379,l));
      gl_FragColor=vec4(c*(.88+.204*dot(normalize(n),normalize(vec3(-.45,.78,.62))))+.025,1.);
    }`,
  })
  const m = new T.Mesh(source.geometry, mat)
  m.geometry.userData.template = true
  root.add(m)
  return {
    root,
    parts: [m],
    animate(t, love, secret, step) {
      uniforms.time.value = t
      uniforms.stepSize.value = step
    },
  }
}
