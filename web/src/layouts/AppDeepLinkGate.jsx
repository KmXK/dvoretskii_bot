import { useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import { getStartParam } from '../startParam'

export default function AppDeepLinkGate() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  const consumed = useRef(false)

  useEffect(() => {
    if (consumed.current) return
    const param = getStartParam()
    let target
    if (param === 'belarus') target = '/belarus'
    else if (/^spy_[A-Z2-9]{6}$/.test(param)) target = '/spy?code=' + param.slice(4)
    else if (/^alias_[A-Z2-9]{6}$/.test(param)) target = '/alias?code=' + param.slice(6)
    else if (/^challenge_[A-Za-z0-9_-]{22}$/.test(param)) target = '/belarus?challenge=' + param.slice(10)
    else if (/^mafia_[A-Z2-9]{6}$/.test(param)) target = '/mafia?code=' + param.slice(6)
    else if (/^duel_[A-Za-z0-9_-]{22}$/.test(param)) target = '/belarus?duel=' + param.slice(5)
    else if (/^(?:bill_\d+|bills_(?:pay|details))$/.test(param)) target = '/bills'
    else return
    consumed.current = true
    if (pathname !== target) navigate(target, { replace: true })
  }, [navigate, pathname])

  return null
}
