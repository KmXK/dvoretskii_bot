import { useState } from 'react'
import { Share2, Users } from 'lucide-react'
import { distance } from './distance'
import { api } from '../api/client'
import { useAuth } from '../context/useAuth'

export default function DailyShare({ day }) {
  const { mode, webApp } = useAuth()
  const [pending, setPending] = useState('')
  const [status, setStatus] = useState('')
  const [fallbackLink, setFallbackLink] = useState('')
  const imagePath = '/api/belarus/daily/' + day.date + '/share-image'
  const filename = 'belarus-' + day.date + '.png'

  async function share(compare) {
    if (pending) return
    const link = new URL('/belarus', window.location.origin)
    if (compare) link.searchParams.set('challenge', day.share_code)
    const title = 'Беларусь дня · ' + day.score.toLocaleString('ru-RU') + ' из 3 000 очков'
    const rounds = day.answers.map((answer, i) => 'Раунд ' + (i + 1) + ' — ' + distance(answer.distance_m))
    const text = [title, 'Ошибка по раундам', ...rounds].join('\n') +
      (compare ? '\nСыграй и сравни наши метки.' : '')
    setPending(compare ? 'compare' : 'result')
    setStatus('')
    setFallbackLink('')
    try {
      if (mode === 'miniapp' && webApp?.isVersionAtLeast?.('8.0') && webApp.shareMessage) {
        const { prepared_message_id } = await api.post(imagePath + (compare ? '?compare=1' : ''))
        webApp.shareMessage(prepared_message_id)
      } else if (mode === 'miniapp' && webApp?.openTelegramLink) {
        webApp.openTelegramLink('https://t.me/share/url?' + new URLSearchParams({ url: link.href, text }))
      } else if (navigator.share) {
        const data = { text, url: link.href }
        if (navigator.canShare?.({ files: [new File([], filename, { type: 'image/png' })] })) {
          const response = await api.raw(imagePath)
          if (!response.ok) throw new Error('Не удалось загрузить карточку')
          data.files = [new File([await response.blob()], filename, { type: 'image/png' })]
        }
        await navigator.share(data)
      } else {
        await navigator.clipboard.writeText(text + '\n' + link.href)
        setStatus('Ссылка скопирована')
      }
    } catch (error) {
      if (error.name !== 'AbortError') {
        setStatus('Не удалось поделиться. Можно отправить ссылку вручную.')
        setFallbackLink(link.href)
      }
    } finally {
      setPending('')
    }
  }

  return <>
    <div className="flex flex-wrap gap-2">
      <button className="rounded-xl bg-gold px-5 py-3 font-bold text-black disabled:opacity-45"
        disabled={!!pending} onClick={() => share(false)}>
        <Share2 className="mr-2 inline" size={16} />{pending === 'result' ? 'Готовим карточку…' : 'Поделиться итогом'}
      </button>
      <button className="rounded-xl bg-spotify-gray px-4 py-3 font-semibold text-white disabled:opacity-45"
        disabled={!!pending} onClick={() => share(true)}>
        <Users className="mr-2 inline" size={16} />{pending === 'compare' ? 'Готовим карточку…' : 'Сравнить игру дня'}
      </button>
    </div>
    {status && <div role="status" className="space-y-2 text-sm text-spotify-text">
      <p>{status}</p>
      {fallbackLink && <a className="block select-all break-all underline" href={fallbackLink}>{fallbackLink}</a>}
    </div>}
    {mode !== 'miniapp' && <a className="inline-block text-sm text-spotify-text underline"
      href={imagePath} download={filename}>Скачать карточку</a>}
  </>
}
