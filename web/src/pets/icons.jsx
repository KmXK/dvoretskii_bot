import { toolStyle } from './toolStyles'
const ivory = '#fff6df',
  peach = '#ffb194',
  pink = '#f68387',
  mint = '#86d6bc',
  blue = '#93d6ed',
  yellow = '#ffcc64'
export default function Art({ name, size = 42, variant = 0 }) {
  const { light, dark, badge } = toolStyle(name, variant) ?? {}
  const emblem = badge && <polygon points={badge.join(' ')} fill={ivory} stroke={dark} strokeWidth="2" />
  const paths = {
    mushroom: (
      <>
        <path d="M18 22h12l3 13q1 8-9 8t-9-8Z" fill={ivory} />
        <path d="M4 23a20 19 0 0 1 40 0Q44 29 24 29T4 23Z" fill="#ef6256" />
        <g fill={ivory} stroke="none">
          <circle cx="23" cy="11" r="4" />
          <circle cx="13" cy="20" r="3" />
          <circle cx="34" cy="19" r="3.5" />
        </g>
      </>
    ),
    shop: (
      <>
        <rect x="7" y="13" width="34" height="29" rx="5" fill={yellow} />
        <path d="M13 42V29a6 6 0 0 1 12 0v13Z" fill={peach} />
        <rect x="29" y="25" width="8" height="9" rx="2" fill={blue} />
        <path
          d="M4 15 10 5h28l6 10v2a5 5 0 0 1-10 0 5 5 0 0 1-10 0 5 5 0 0 1-10 0 5 5 0 0 1-10 0Z"
          fill={pink}
        />
        <path d="m17 6-3 10a5 5 0 0 0 10 0V6m7 0 3 10a5 5 0 0 0 10 0L38 6" fill={ivory} />
      </>
    ),
    noToy: (
      <>
        <circle cx="24" cy="24" r="18" fill={ivory} />
        <path d="m18 18 12 12m0-12L18 30" strokeWidth="3" />
      </>
    ),
    ball: (
      <>
        <circle cx="24" cy="24" r="19" fill="#f78078" />
        <path d="M5 22q16 8 34-10 3 4 4 10Q25 37 7 32Q5 28 5 22Z" fill={ivory} />
        <path d="M12 17q2-5 8-6" stroke={ivory} strokeWidth="3" />
      </>
    ),
    football: (
      <>
        <circle cx="24" cy="24" r="19" fill={ivory} />
        <g stroke="#38374b" fill="#38374b" strokeWidth="1.5">
          <path d="m23 15 8 6-3 9H18l-3-9Z M16 7l7 3 7-4 Q24 4 16 7 M6 18l5 8-3 6 Q4 27 6 18 M42 17l-6 7 4 8Q44 25 42 17 M16 41l7-5 8 5 Q23 45 16 41" />
          <path d="M23 15V8m8 13 6 4m-22-4-5 5m8 4-2 10m12-10 3 10" fill="none" />
        </g>
      </>
    ),
    tennis: (
      <>
        <circle cx="24" cy="24" r="19" fill="#bcdf48" />
        <path d="M8 16q20 2 14-9m4 35q-8-16 15-12" stroke={ivory} strokeWidth="3.5" />
      </>
    ),
    beach: (
      <>
        <circle cx="24" cy="24" r="19" fill={ivory} />
        <g strokeWidth="1.25">
          <path d="M19 17Q21 8 32 7Q25 4 17 6Q14 11 19 17Z" fill={pink} />
          <path d="M19 17Q11 12 6 19Q3 30 12 39Q8 23 19 17Z" fill={mint} />
          <path d="M19 17Q36 11 43 23Q44 32 36 39Q37 24 19 17Z" fill={blue} />
          <path d="M19 17Q14 36 21 43Q29 44 34 40Q23 34 19 17Z" fill={yellow} />
        </g>
        <ellipse cx="19" cy="17" rx="4" ry="3" fill={ivory} />
      </>
    ),
    basket: (
      <g transform="rotate(22 24 24)">
        <circle cx="24" cy="24" r="19" fill="#ff914a" />
        <path d="M24 5v38M5 24h38M12 10q13 14 0 28M36 10q-13 14 0 28" strokeWidth="2.6" />
      </g>
    ),
    carrot: (
      <>
        <path d="M24 17q-3-15 4-13 4 1 3 8 6-12 11-6 3 4-7 11 7-1 8 3 0 7-14 3Z" fill="#8dca72" />
        <path d="M6 38Q14 5 28 16T10 43q-6 2-4-5Z" fill="#ff9b42" />
        <path d="m15 21 5 4m6 8 3 2" stroke="#bc592f" />
        <path d="m11 34 3-7" stroke={ivory} strokeWidth="2.6" />
      </>
    ),
    duck: (
      <>
        <path d="M13 24A10 10 0 1 1 28 21Q36 26 43 20q4 23-22 21C7 40 4 30 13 24Z" fill={yellow} />
        <path d="M10 15Q-5 16 12 22Z" fill="#f78238" />
        <circle cx="16" cy="14" r="1.5" fill="#764631" />
        <path d="M18 29q9 0 16-2-5 13-16 5Z" fill="#ffe392" />
        <path d="M21 10q3 1 4 4" stroke={ivory} strokeWidth="2.6" />
      </>
    ),
    yarn: (
      <>
        <path d="M26 37q4 8 11 5l7-1" strokeWidth="5" />
        <path d="M26 37q4 8 11 5l7-1" strokeWidth="1.8" stroke="#c7a2eb" />
        <circle cx="23" cy="23" r="18" fill="#ba94df" />
        <path
          d="M8 14q19-1 31 16M14 8q18 1 27 15M7 29q8-10 18-11m-14 17q5-10 20-13M18 39q6-11 17-13m-9 5 5 7m-1-11 6 8"
          stroke="#81549e"
        />
        <path d="M11 23q5-5 10-6" stroke="#f8dfff" strokeWidth="3" />
      </>
    ),
    mouse: (
      <>
        <path d="M35 32q12 0 8-10" strokeWidth="5" />
        <path d="M35 32q12 0 8-10" strokeWidth="1.8" stroke="#ffafba" />
        <ellipse cx="15" cy="17" rx="7" ry="8" fill="#ffaeba" />
        <path d="M5 31Q9 16 25 16q15 0 14 14-1 12-29 6Z" fill="#99afcf" />
        <circle cx="25" cy="16" r="8" fill="#b9c9e2" />
        <circle cx="25" cy="16" r="4.8" fill="#ffafba" stroke="none" />
        <circle cx="14" cy="27" r="1.6" fill="#764631" />
        <circle cx="7" cy="33" r="3.7" fill="#ff8798" />
        <path d="M33 25q2 2 1 5" stroke={ivory} strokeWidth="2.5" />
      </>
    ),
    rings: (
      <>
        <circle cx="24" cy="8" r="4.5" fill="#ffe9b8" />
        {['#ee7a85', '#ffb04e', '#ffde77', '#83cec0', '#9392db'].map((color, i) => (
          <g key={color} transform={'translate(0 ' + (34 - i * 6) + ')'}>
            <rect x={5 + i * 2.2} width={38 - i * 4.4} height="9" rx="4.5" fill={color} />
            <path d={'M' + (10 + i * 2.2) + ' 4h3'} stroke={ivory} />
          </g>
        ))}
      </>
    ),
    pets: (
      <>
        <path fill={peach} d="M7 29q-4-10-1-20 1-4 12 4 5-2 12 0 11-9 12-4 3 10-1 20c0 18-34 18-34 0Z" />
        <path fill={pink} d="m10 13 6 4-6 3Zm28 0-6 4 6 3Z" stroke="none" />
        <ellipse fill={ivory} cx="24" cy="33" rx="11" ry="7" stroke="none" />
        <path d="M15 25v2m18-2v2m-13 4q2 3 4 0 2 3 4 0m-5-2h2" strokeWidth="2.8" />
      </>
    ),
    room: (
      <>
        <path d="M7 29V15q0-6 7-6h20q7 0 7 6v14M11 38v4m26-4v4" fill={mint} />
        <path
          d="M14 28v-6a5.5 5.5 0 1 0-11 0l2 13q0 4 5 4h28q5 0 5-4l2-13a5.5 5.5 0 1 0-11 0v6Z"
          fill={mint}
        />
        <path d="M12 32h24M24 13v10" opacity=".4" />
        <rect x="16" y="13" width="13" height="13" rx="4" fill={yellow} transform="rotate(-13 22 20)" />
      </>
    ),
    yard: (
      <>
        <circle cx="34" cy="12" r="8" fill={yellow} />
        <path d="M6 38q2-9 16-8t20 8q-8 7-36 0Z" fill="#abe180" />
        <path d="M16 36V21h6v15" fill="#de976b" />
        <path fill="#94d58e" d="M10 15C8-1 30-1 29 15c13 8 1 18-10 12C8 33-4 22 10 15Z" />
        <path d="M11 15q0-6 6-7" stroke={ivory} strokeWidth="3" />
      </>
    ),
    album: (
      <>
        <rect x="6" y="7" width="29" height="35" rx="4" transform="rotate(-9 20 24)" fill="#b9adeb" />
        <g transform="rotate(10 27 23)">
          <rect x="13" y="5" width="30" height="36" rx="4" fill={ivory} />
          <rect x="17" y="10" width="22" height="22" rx="2" fill={blue} />
          <path d="M18 26q6-10 10-4t10-2v11H18Z" fill={mint} stroke="none" />
          <circle cx="24" cy="16" r="3" fill={yellow} stroke="none" />
        </g>
      </>
    ),
    sponge: (
      <g transform="rotate(-25 24 24)">
        <rect x="4" y="15" width="39" height="23" rx="7" fill={dark} />
        <rect x="4" y="10" width="39" height="22" rx="7" fill={light} />
        <path stroke={dark} strokeWidth="3" d="M11 17h1m0 8h1m21-9h1m0 9h1" />
        <g transform="translate(24 21) scale(.8)">{emblem}</g>
      </g>
    ),
    foam: (
      <>
        <path
          d="M9 34q-10-6 0-14c-2-9 8-11 13-6 2-11 18-9 16 4 13 4 6 20-3 17q-7 11-17 1-6 4-9-2Z"
          fill={light}
        />
        <path d="M12 23q0-5 5-5m10-1q0-5 5-5" stroke="white" strokeWidth="3" />
        <circle cx="11" cy="7" r="4" fill={ivory} />
        <g transform="translate(24 26) scale(.85)">{emblem}</g>
      </>
    ),
    brush: (
      <g transform="rotate(36 24 24)">
        <path d="M21 25h7l1 15a5 5 0 0 1-10 0Z" fill={light} />
        <ellipse cx="24" cy="16" rx="13" ry="14" fill={dark} />
        <ellipse cx="24" cy="15" rx="10" ry="11" fill={light} />
        {emblem ? (
          <g transform="translate(24 15) scale(.78)">{emblem}</g>
        ) : (
          <path d="M20 11v1m8-1v1m-4 3v1m-4 3v1m8-1v1" strokeWidth="2.8" />
        )}
      </g>
    ),
    hand: (
      <>
        <path
          fill="#ffd6aa"
          d="M11 36 4 24q-2-8 5-5l6 6-4-14q-1-7 5-5l5 13-1-13q2-6 6-2l2 15 2-12q5-4 6 3l-1 12 4-7q6-2 5 4l-4 16q-10 17-29 1Z"
        />
        <path d="M15 25q7 0 7 6" />
      </>
    ),
    care: (
      <>
        <path d="M4 23h40l-5 12q-2 5-8 5H17q-6 0-8-5Z" fill={mint} />
        <path d="M12 39v3m24-3v3" />
        <path d="M6 23Q2 12 15 14q4-16 15-3 11-2 11 12Z" fill="white" />
        <rect x="2" y="21" width="44" height="6" rx="3" fill={blue} />
        <circle cx="39" cy="6" r="3" fill={blue} />
      </>
    ),
  }
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 48 48"
      stroke="#764631"
      fill="none"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden
    >
      {paths[name]}
    </svg>
  )
}
