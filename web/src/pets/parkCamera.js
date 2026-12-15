// Plain video stays behind the 3D canvas and never leaves the device.
export function parkCamera(video, status) {
  let request
  function stop(mode = 'preview') {
    if (!request) return
    clearTimeout(request.timer)
    request = null
    for (const track of video.srcObject?.getTracks() ?? []) track.stop()
    video.srcObject = null
    status(mode)
  }
  async function start() {
    if (request) return
    const attempt = { timer: setTimeout(() => stop('cameraTimeout'), 12000) }
    request = attempt
    status('openingCamera')
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' } },
        audio: false,
      })
      if (request !== attempt) {
        for (const track of stream.getTracks()) track.stop()
        return
      }
      video.srcObject = stream
      stream.getVideoTracks()[0].addEventListener(
        'ended',
        () => {
          if (request === attempt) stop('cameraError')
        },
        { once: true },
      )
      await video.play()
      if (request !== attempt) return
      clearTimeout(attempt.timer)
      status('camera')
    } catch (error) {
      if (request === attempt) stop(error.name === 'NotAllowedError' ? 'denied' : 'cameraError')
    }
  }
  return { start, stop }
}
