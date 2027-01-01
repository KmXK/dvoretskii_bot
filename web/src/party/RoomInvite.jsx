import { useState } from 'react'
import { Copy, LoaderCircle, Send } from 'lucide-react'
import { api } from '../api/client'
import { useAuth } from '../context/useAuth'
import { useToast } from '../context/useToast'
import { shareInvitation, titles } from './links'
import RoomQR from './RoomQR'

export default function RoomInvite({ game, code, invite, className, codeClass, buttonClass }) {
  const { mode, webApp } = useAuth()
  const toast = useToast()
  const [busy, setBusy] = useState(false)
  const [fallback, setFallback] = useState('')
  const url = invite || location.origin + '/' + game + '?code=' + code
  const text = titles[game] + ' · Код комнаты ' + code

  async function copy(value) {
    try {
      await navigator.clipboard.writeText(value)
      toast.success(value === code ? 'Код скопирован' : 'Ссылка скопирована')
    } catch {
      setFallback(value)
    }
  }

  async function share() {
    if (busy) return
    setBusy(true)
    setFallback('')
    const telegram = mode === 'miniapp'
    try {
      await shareInvitation(async () => {
        const prepared = telegram && webApp?.isVersionAtLeast?.('8.0') && webApp.shareMessage
        const filename = game + '.png'
        const file = !telegram && navigator.share &&
          navigator.canShare?.({ files: [new File([], filename, { type: 'image/png' })] })
        if (prepared || file) {
          const response = await api.raw('/api/' + game + '/invite', {
            method: prepared ? 'POST' : 'GET', headers: { 'X-Room-Code': code },
          })
          if (response.status === 409) {
            toast.error('Приглашение больше недоступно')
            return true
          }
          if (response.ok && prepared) {
            const message = await response.json()
            webApp.shareMessage(message.prepared_message_id)
            return true
          }
          if (response.ok && file) {
            const image = new File([await response.blob()], filename, { type: 'image/png' })
            await navigator.share({ files: [image], text, url })
            return true
          }
        }
        return false
      }, () => {
        const link = 'https://t.me/share/url?' + new URLSearchParams({ url, text })
        if (telegram && webApp?.openTelegramLink) return webApp.openTelegramLink(link)
        if (!telegram && navigator.share) return navigator.share({ text, url })
        window.open(link, '_blank', 'noopener')
      })
    } catch (error) {
      if (error.name !== 'AbortError') setFallback(url)
    } finally {
      setBusy(false)
    }
  }

  return <>
    <div className={'party-invite ' + className}>
      <button type="button" className={codeClass} aria-label={'Скопировать код ' + code} onClick={() => copy(code)}>
        {code} <Copy size={16} />
      </button>
      <RoomQR game={game} code={code} url={url} />
      <button type="button" className={buttonClass} onClick={share} disabled={busy} aria-busy={busy}>
        {busy ? <LoaderCircle size={16} className="animate-spin" /> : <Send size={16} />} Пригласить
      </button>
    </div>
    {fallback && <input aria-label="Для копирования" className="w-full" value={fallback} readOnly onFocus={e => e.target.select()} />}
  </>
}
