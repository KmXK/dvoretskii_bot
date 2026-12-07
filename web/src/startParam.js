import WebApp from '@twa-dev/sdk'

export function getStartParam() {
  const query = new URLSearchParams(window.location.search)
  return WebApp?.initDataUnsafe?.start_param || query.get('tgWebAppStartParam') || query.get('startapp') || ''
}
