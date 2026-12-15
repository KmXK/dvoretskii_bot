// The back edge of the floor sits just above the midpoint of every interior.
// Keep that midpoint fixed when cover crops a tall image on a wide screen.
// The lawn has a different horizon and is framed from the top.
function anchor(yard) {
  return yard ? 0 : 0.5
}

export function backdrop(url, yard) {
  return 'url(' + url + ') center ' + 100 * anchor(yard) + '% / cover'
}

export function photoCrop(image, w, h, yard) {
  const scale = Math.max(w / image.width, h / image.height)
  const width = image.width * scale
  const height = image.height * scale
  return [(w - width) / 2, (h - height) * anchor(yard), width, height]
}

export function roomView(mode, tall, w, h) {
  const compact = Math.max(0, Math.min(1, (780 - h) / 220))
  const studio = mode === 'studio'
  const edit = mode === 'edit'
  const meal = mode === 'meal'
  const zoomOut = edit ? 1.21 : studio ? 1.12 : 1 + 0.12 * compact
  const floor = studio ? 0.59 : edit || meal ? 0.616 : 0.665 - 0.04 * compact
  return {
    height: Math.max((tall ? 7.34 : 5.86) * zoomOut, (3.14 * h) / w),
    floor,
    elevation: meal ? 5.82 : 3.4,
  }
}
