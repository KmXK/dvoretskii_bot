let pending

export function loadYandex(key) {
  if (pending) return pending
  pending = new Promise((resolve, reject) => {
    const script = document.createElement('script')
    const timer = setTimeout(fail, 15000)
    function fail() {
      clearTimeout(timer)
      script.remove()
      pending = null
      reject(new Error('Яндекс Карты не загрузились'))
    }
    script.async = true
    script.src = 'https://api-maps.yandex.ru/2.1/?' + new URLSearchParams({
      apikey: key, lang: 'ru_RU', coordorder: 'latlong',
    })
    script.onerror = fail
    script.onload = () => {
      if (!window.ymaps) return fail()
      window.ymaps.ready(() => {
        clearTimeout(timer)
        resolve(window.ymaps)
      })
    }
    document.head.appendChild(script)
  })
  return pending
}

export const countryBounds = [[51.2, 23.1], [56.2, 32.9]]
