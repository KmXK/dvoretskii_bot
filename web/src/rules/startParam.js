import WebApp from '@twa-dev/sdk'

export function rulesTarget() {
  const params = new URLSearchParams(location.search)
  const raw = WebApp?.initDataUnsafe?.start_param || params.get('tgWebAppStartParam') || params.get('startapp') || ''
  return /^rules_(-?\d+)(?:_([a-f0-9]{24}))?$/.exec(raw)
}
