import { useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { roomTarget } from '../party/links'
import { getStartParam } from '../startParam'
import { settingsTarget } from '../pages/settings'

export default function AppDeepLinkGate() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const consumed = useRef(false)

  useEffect(() => {
    if (consumed.current) return
    const param = getStartParam()
    let target = settingsTarget(param) || roomTarget(param)
    if (/^game_(alias_game|crocodile|spy|mafia|poker|durak|blackjack|boardgames|casino)$/.test(param)) {
      target = param === 'game_alias_game' ? '/alias' : '/' + param.slice(5)
    } else if (param === 'pets') target = '/pets'
    else if (/^pets_[A-Za-z0-9_-]{24,490}$/.test(param)) target = '/pets?invite=' + param.slice(5)
    else if (param === 'belarus') target = '/belarus'
    else if (/^challenge_[A-Za-z0-9_-]{22}$/.test(param)) target = '/belarus?challenge=' + param.slice(10)
    else if (/^duel_[A-Za-z0-9_-]{22}$/.test(param)) target = '/belarus?duel=' + param.slice(5)
    else if (/^(?:bill_\d+|bills_(?:pay|details))$/.test(param)) target = '/bills'
    if (!target) return
    consumed.current = true
    if (pathname !== target) navigate(target, { replace: true })
  }, [navigate, pathname])

  return null
}
