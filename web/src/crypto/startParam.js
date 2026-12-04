import WebApp from '@twa-dev/sdk'

export function cryptoTarget() {
  const params = new URLSearchParams(location.search)
  const raw = WebApp?.initDataUnsafe?.start_param || params.get('tgWebAppStartParam') || params.get('startapp') || ''
  return /^cr_(-?\d+)_([wp][a-f0-9]{24})_(symbol|quote|lines)$/.exec(raw)
}
