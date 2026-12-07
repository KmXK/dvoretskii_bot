import { useEffect } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import WebApp from '@twa-dev/sdk'

export function useTelegramBackButton() {
  const location = useLocation()
  const navigate = useNavigate()

  useEffect(() => {
    const btn = WebApp?.BackButton
    if (!btn) return

    if (location.pathname === '/') {
      btn.hide()
      return
    }

    const handleBack = () => {
      // BrowserRouter starts at index zero, including on Telegram deep links.
      if (window.history.state?.idx > 0) navigate(-1)
      else navigate('/', { replace: true })
    }

    btn.onClick(handleBack)
    btn.show()
    return () => {
      btn.offClick(handleBack)
      btn.hide()
    }
  }, [location.pathname, navigate])
}
