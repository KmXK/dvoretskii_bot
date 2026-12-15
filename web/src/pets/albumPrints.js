import * as T from 'three'
import { coats, grades, rarity } from './fur'

const width = 480,
  height = 1152

function print(paint) {
  const sheet = document.createElement('canvas')
  sheet.width = width
  sheet.height = height
  const texture = new T.CanvasTexture(sheet)
  texture.colorSpace = T.SRGBColorSpace
  texture.anisotropy = 4
  const ctx = sheet.getContext('2d')
  ctx.textAlign = 'center'
  paint(ctx, texture)
  return texture
}

function rect(ctx, x, y, w, h, r, color) {
  ctx.fillStyle = color
  ctx.beginPath()
  ctx.roundRect(x, y, w, h, r)
  ctx.fill()
}

export function coverPrint() {
  return print((ctx) => {
    const gold = '#ffdb91'
    const leather = ctx.createLinearGradient(0, 0, width, height)
    leather.addColorStop(0, '#ce6951')
    leather.addColorStop(0.5, '#ab403e')
    leather.addColorStop(1, '#7b3033')
    rect(ctx, 0, 0, width, height, 18, leather)
    ctx.fillStyle = '#722c3070'
    ctx.fillRect(18, 0, 11, height)
    ctx.strokeStyle = gold
    ctx.lineWidth = 3
    ctx.setLineDash([9, 8])
    ctx.beginPath()
    ctx.roundRect(44, 21, 416, height - 42, 30)
    ctx.stroke()
    ctx.setLineDash([])
    ctx.translate(252, 529)
    ctx.fillStyle = gold
    for (const y of [-360, 460]) {
      ctx.fillRect(-127, y, 92, 3)
      ctx.fillRect(35, y, 92, 3)
      ctx.save()
      ctx.translate(0, y)
      ctx.rotate(Math.PI / 4)
      ctx.fillRect(-10, -10, 20, 20)
      ctx.restore()
    }
    ctx.font = '950 68px "Nunito Variable", sans-serif'
    ctx.fillText('Чистые', 0, 224)
    ctx.fillText('лапки', 0, 296)
    ctx.font = '900 35px "Nunito Variable", sans-serif'
    ctx.fillText('А Л Ь Б О М', 0, -180)
    for (const [x, y] of [
      [-117, -96],
      [113, 101],
      [135, -65],
      [-141, 81],
    ]) {
      ctx.fillText('✦', x, y)
    }
  })
}

export function pagePrint(spread, left, home, queue, stage) {
  return print((ctx, texture) => {
    ctx.fillStyle = '#fff3d7'
    ctx.fillRect(0, 0, width, height)
    if (left) {
      // The left page is also the back of a turning sheet.
      texture.repeat.x = -1
      texture.offset.x = 1
    }
    for (let row = 0; row < 3; row++) {
      const i = 2 * row + (left ? 0 : 1)
      const coat = (spread % 3) * 6 + i
      const pet = home.seen.find((p) => p.kind === Math.floor(spread / 3) && p.coat === coat)
      const grade = rarity(home.tiers, coat)
      const level = grades.indexOf(grade)
      const tint = ['#a16336', '#207869', '#8b4eaf', '#bb3d63'][level]
      function card(image) {
        ctx.save()
        ctx.translate(left ? 229 : 251, 202 + row * 375)
        ctx.rotate([-0.04, 0.038, 0.025, -0.032, -0.028, 0.042][i])
        ctx.shadowColor = '#74391b55'
        ctx.shadowOffsetY = 7
        ctx.shadowBlur = 12
        rect(ctx, -194, -169, 388, 338, 6, '#fffefa')
        ctx.shadowColor = 'transparent'
        const bg = ctx.createRadialGradient(0, -84, 36, 0, -58, 214)
        bg.addColorStop(0, '#fff8e9')
        bg.addColorStop(1, ['#edc399', '#a6dbc8', '#ceb2eb', '#f7a8b7'][level])
        rect(ctx, -182, -157, 364, 214, 3, bg)
        if (image) ctx.drawImage(image, -107, -157, 214, 214)
        else if (!pet) {
          ctx.fillStyle = tint
          ctx.font = '950 110px "Nunito Variable", sans-serif'
          ctx.fillText('?', 0, -9)
        }
        ctx.fillStyle = '#643c2f'
        ctx.font = '950 44px "Nunito Variable", sans-serif'
        ctx.fillText(coats[coat][0], 0, 106, 354)
        ctx.fillStyle = tint
        ctx.font = '850 34px "Nunito Variable", sans-serif'
        ctx.fillText(grade, 0, 147)
        ctx.rotate(-0.06)
        ctx.fillStyle = i % 3 === 1 ? '#82c7bc99' : '#f5bc82aa'
        ctx.fillRect(-55, -181, 133, 33)
        ctx.restore()
      }
      card()
      if (pet)
        queue.push(() => {
          card(stage.portrait(pet))
          texture.needsUpdate = true
        })
    }
  })
}
