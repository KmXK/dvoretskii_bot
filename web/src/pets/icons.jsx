const ivory = '#fff6df',
  peach = '#ffb194',
  pink = '#f68387',
  mint = '#86d6bc',
  blue = '#93d6ed',
  yellow = '#ffcc64'
export default function Art({ name, size = 42 }) {
  const paths = {
    ball: (
      <>
        <circle cx="24" cy="24" r="20" fill={pink} />
        <path d="M4 23Q24 35 43 16M5 29Q22 42 44 22" stroke="white" strokeWidth="3" />
        <circle cx="16" cy="14" r="4" fill="white" stroke="none" />
      </>
    ),
    carrot: (
      <>
        <path d="M26 17Q21 3 29 4l4 9Q42-3 42 7l-6 10q16 4 5 7H30Z" fill={mint} />
        <path d="M5 43Q14 5 28 16T5 43Z" fill="#f99749" />
        <path d="m15 23 5 4m4 5 1 1" />
      </>
    ),
    duck: (
      <>
        <path d="M14 24Q4 19 11 9T29 23Q35 28 43 20q4 23-22 21T14 24Z" fill={yellow} />
        <path d="M10 15Q-5 16 12 22Z" fill={peach} />
        <circle cx="16" cy="13" r="1.5" />
        <path d="M19 30q6 8 15 0" />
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
        <rect x="4" y="15" width="39" height="23" rx="7" fill="#71bc99" />
        <rect x="4" y="10" width="39" height="22" rx="7" fill="#afe2bb" />
        <path stroke="#71bc99" strokeWidth="4" d="M12 18h1m8 7h1m8-10h1m5 9h1" />
      </g>
    ),
    foam: (
      <>
        <path
          d="M9 34q-10-6 0-14c-2-9 8-11 13-6 2-11 18-9 16 4 13 4 6 20-3 17q-7 11-17 1-6 4-9-2Z"
          fill={blue}
        />
        <path d="M12 23q0-5 5-5m10-1q0-5 5-5" stroke="white" strokeWidth="3" />
        <circle cx="11" cy="7" r="4" fill={ivory} />
      </>
    ),
    brush: (
      <g transform="rotate(36 24 24)">
        <path d="M21 25h7l1 15a5 5 0 0 1-10 0Z" fill="#ebb17c" />
        <ellipse cx="24" cy="16" rx="13" ry="14" fill={pink} />
        <ellipse cx="24" cy="15" rx="10" ry="11" fill={peach} />
        <path d="M20 11v1m8-1v1m-4 3v1m-4 3v1m8-1v1" strokeWidth="2.8" />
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
