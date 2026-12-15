import { useCallback } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../context/useAuth'
import Game from './Game'
import { openShareDialog } from './share'

const write = (data) => api.post('/api/pets', data)

export default function PetsPage() {
  const { webApp, mode } = useAuth()
  const navigate = useNavigate()
  const [params] = useSearchParams()
  const invite = params.get('invite')
  const read = useCallback(
    () => api.get('/api/pets' + (invite ? '?invite=' + encodeURIComponent(invite) : '')),
    [invite],
  )
  async function share(blob, code) {
    const res = await api.raw('/api/pets/share' + (code ? '?invite=' + encodeURIComponent(code) : ''), {
      method: 'POST',
      body: blob,
      headers: { 'Content-Type': 'image/jpeg' },
    })
    if (!res.ok) throw Error('Не удалось подготовить фото для Telegram')
    const { id } = await res.json()
    await openShareDialog(id, window.Telegram?.WebView, webApp)
  }
  return (
    <Game
      key={invite}
      invite={invite}
      read={read}
      startPark={params.get('park') === '1'}
      openBrowser={
        mode === 'miniapp' && webApp?.openLink
          ? () => webApp.openLink(new URL('/pets?park=1', location.origin).href)
          : null
      }
      write={write}
      exit={() => navigate('/')}
      restart={() => (invite ? navigate('/pets', { replace: true }) : location.reload())}
      telegram={
        mode === 'miniapp' && webApp?.isVersionAtLeast?.('8.0') && webApp?.shareMessage ? share : null
      }
    />
  )
}
