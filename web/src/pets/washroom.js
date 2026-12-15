import * as T from 'three'

// One continuous room around the rug. Single-sided walls let the camera
// pass through the near wall when orbiting at paw height.
function paint(width, height, draw) {
  const tile = document.createElement('canvas')
  tile.width = width
  tile.height = height
  const ctx = tile.getContext('2d')
  draw(ctx)
  const texture = new T.CanvasTexture(tile)
  texture.colorSpace = T.SRGBColorSpace
  texture.anisotropy = 4
  return texture
}

function wall(room, window) {
  return paint(1536, 768, (ctx) => {
    ctx.fillStyle = ['#efbc9a', '#b6d6c3', '#85799c'][room]
    ctx.fillRect(0, 0, 1536, 768)
    ctx.fillStyle = ['#f7d8ba', '#e3e7d2', '#b8a4b3'][room]
    ctx.fillRect(0, 548, 1536, 220)
    for (let x = 0; x < 1536; x += 48) {
      ctx.fillStyle = '#7b412839'
      ctx.fillRect(x, 548, 2, 220)
      ctx.fillStyle = '#fff9e385'
      ctx.fillRect(x + 2, 548, 2, 220)
    }
    const shade = ctx.createLinearGradient(0, 544, 0, 768)
    shade.addColorStop(0, '#9a523441')
    shade.addColorStop(0.13, '#ffefc90a')
    shade.addColorStop(0.8, '#b8532003')
    shade.addColorStop(1, '#74362430')
    ctx.fillStyle = shade
    ctx.fillRect(0, 544, 1536, 224)
    ctx.fillStyle = room === 2 ? '#dec4c2' : '#fff1db'
    ctx.fillRect(0, 532, 1536, 16)
    if (!window) return
    ctx.shadowColor = '#94523147'
    ctx.shadowBlur = 18
    ctx.shadowOffsetY = 10
    ctx.fillRect(505, 66, 526, 430)
    ctx.shadowColor = 'transparent'
    ctx.save()
    ctx.beginPath()
    ctx.rect(524, 85, 488, 330)
    ctx.clip()
    const sky = ctx.createLinearGradient(0, 85, 0, 415)
    sky.addColorStop(0, room === 2 ? '#474076' : '#a9e3ff')
    sky.addColorStop(0.52, room === 2 ? '#9586be' : '#ffffd3')
    sky.addColorStop(1, room === 2 ? '#203959' : '#98c554')
    ctx.fillStyle = sky
    ctx.fillRect(524, 85, 488, 330)
    const colors = room === 2 ? ['#fff8cd', '#937fa9', '#cbc7ff'] : ['#89bb57', '#c4df64', '#ffffc2']
    for (let i = 0; i < 245; i++) {
      const x = 520 + ((i * 193) % 498)
      const y = 261 + ((i * 61) % 219) - Math.abs(x - 768) * 0.62
      const r = 9 + ((i * 37) % 49)
      const light = ctx.createRadialGradient(x, y, 0, x, y, r)
      light.addColorStop(0, colors[i % 3] + 'bd')
      light.addColorStop(1, colors[i % 3] + '00')
      ctx.fillStyle = light
      ctx.fillRect(x - r, y - r, 2 * r, 2 * r)
    }
    ctx.restore()
    ctx.fillRect(760, 80, 16, 344)
    ctx.fillRect(516, 244, 510, 15)
    ctx.fillRect(487, 419, 562, 18)
  })
}

export function washroom(group, room, trim) {
  const walls = [wall(room, false), wall(room, true)]
  function plane(width, height, map) {
    const mesh = new T.Mesh(new T.PlaneGeometry(width, height), new T.MeshBasicMaterial({ map }))
    group.add(mesh)
    return mesh
  }
  for (let i = 0; i < 4; i++) {
    const panel = plane(12.01, 6.1, walls[Number(i === 2)])
    panel.rotation.y = (Math.PI * i) / 2
    panel.position.set(0, 3, -6).applyQuaternion(panel.quaternion)
  }
  const planks = paint(1024, 1024, (ctx) => {
    for (let x = 0; x < 1024; x += 64) {
      ctx.fillStyle = room === 2 ? '#ae8175' : '#efbb85'
      ctx.fillRect(x, 0, 64, 1024)
      ctx.fillStyle = '#fff3c9'
      ctx.globalAlpha = ((x * 7) % 17) / 80
      ctx.fillRect(x, 0, 64, 1024)
      ctx.globalAlpha = 1
      ctx.fillStyle = '#a757292e'
      ctx.fillRect(x, 0, 1, 1024)
      ctx.fillRect(x, (x * 13) % 1024, 64, 1)
      for (let i = 0; i < 48; i++) {
        ctx.fillStyle = i % 2 ? '#ffefc818' : '#9a582309'
        ctx.fillRect(x + ((i * 37) % 64), (i * 111 + x) % 1024, 1, 158)
      }
    }
  })
  planks.wrapS = planks.wrapT = T.RepeatWrapping
  planks.repeat.set(2, 2)
  const floor = plane(12, 12, planks)
  floor.rotation.x = -Math.PI / 2
  floor.position.y = -0.024
  const mat = paint(1024, 1024, (ctx) => {
    const dot = (x, y, r, color) => {
      ctx.fillStyle = color
      ctx.beginPath()
      ctx.arc(x, y, r, 0, Math.PI * 2)
      ctx.fill()
    }
    dot(512, 512, 510, trim)
    dot(512, 512, 504, room === 2 ? '#edd5c1' : '#fff0d2')
    for (let i = 0; i < 42000; i++) {
      const x = (i * 127.17) % 1024,
        y = (i * i * 0.047) % 1024
      if ((x - 512) ** 2 + (y - 512) ** 2 < 500 ** 2) dot(x, y, 1.8, '#b67b3811')
    }
    for (const [x, y] of [
      [342, 810],
      [416, 853],
      [392, 742],
    ]) {
      dot(x, y, 16, '#c2935b75')
      for (let j = -1; j <= 1; j++) dot(x + j * 16, y - 26 + j * j * 6, 6, '#c2935b75')
    }
  })
  const rug = plane(5.5, 5.5, mat)
  rug.material.alphaTest = 0.5
  rug.rotation.x = -Math.PI / 2
  const bowl = new T.Mesh(
    new T.LatheGeometry(
      [
        [0, 0],
        [0.44, 0],
        [0.52, 0.24],
        [0.52, 0.268],
        [0.49, 0.28],
        [0.46, 0.259],
        [0.42, 0.145],
        [0, 0.145],
      ].map(([x, y]) => new T.Vector2(x, y)),
      64,
    ),
    new T.MeshStandardMaterial({ color: 0xb1ce97 }),
  )
  bowl.position.set(2.05, 0, 1.38)
  group.add(bowl)
  const water = new T.Mesh(new T.CircleGeometry(0.445, 64), new T.MeshBasicMaterial({ color: 0xc2ece4 }))
  water.position.y = 0.212
  water.rotation.x = -Math.PI / 2
  bowl.add(water)
}
