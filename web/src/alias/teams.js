import { Flame, Orbit, Zap, Ghost } from 'lucide-react'

const icons = [Flame, Orbit, Zap, Ghost]

export function roomTeams(room) {
  return room.names.slice(0, room.teams).map((title, i) => ({ title, Icon: icons[i] }))
}

export function goalTitle(n) {
  if (!n) return 'Один круг'
  return 'До ' + n + (n % 10 === 1 && n % 100 !== 11 ? ' очка' : ' очков')
}
