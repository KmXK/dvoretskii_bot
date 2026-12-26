import mime from './mime.webp'

// A hand-lettered arch with an extruded edge, independent of installed fonts.
const glyphs = {
  К: 'M0 0H16V23L29 0H47L30 29L48 62H29L16 36V62H0Z',
  Р: 'M0 0H22Q46 0 46 22Q46 44 17 43V62H0ZM17 14V29Q30 30 30 21Q30 13 17 14Z',
  О: 'M24 -1Q48 -1 48 31Q48 63 24 63Q0 63 0 31Q0 -1 24 -1ZM24 14C14 14 14 48 24 48C34 48 34 14 24 14Z',
  Д: 'M0 48H5Q12 33 11 0H48V48H53V71H39V62H14V71H0ZM21 48H32V14H26Q25 37 21 48Z',
  И: 'M0 0H16V31L32 0H48V62H32V31L16 62H0Z',
  Л: 'M0 48Q10 51 9 0H49V62H32V15H25Q26 67 0 62Z',
}
function Logo() {
  return <svg className="cr-logo" viewBox="0 0 450 120" aria-label="Крокодил" role="img">
    <defs>
      <linearGradient id="cr-face" x2="0" y2="1">
        <stop stopColor="#fffde7"/><stop offset=".54" stopColor="#ffedb4"/><stop offset="1" stopColor="#ffc055"/>
      </linearGradient>
      <g id="cr-type" fillRule="evenodd">
        {Array.from('КРОКОДИЛ', (letter, i) => {
          const t = i - 3.5
          return <path key={i} d={glyphs[letter]} transform={`translate(${[11,66,117,171,224,277,337,391][i]} ${10 + 1.65*t*t}) rotate(${t*3.4} 24 31)`}/>
        })}
      </g>
    </defs>
    <g strokeLinejoin="round" paintOrder="stroke">
      <use href="#cr-type" y="7" stroke="#351810" strokeWidth="13" fill="#351810"/>
      <use href="#cr-type" stroke="#351810" strokeWidth="11" fill="#351810"/>
      <use href="#cr-type" y="5" stroke="#bb581a" strokeWidth="4" fill="#bb581a"/>
      <use href="#cr-type" fill="url(#cr-face)" stroke="#fff1c1" strokeWidth="2.6"/>
    </g>
  </svg>
}

export default function Poster({ compact = false }) {
  return <div className={'cr-poster' + (compact ? ' compact' : '')}>
    <img src={mime} alt="" fetchPriority="high"/>
    <div className="cr-dust" aria-hidden="true">{Array.from({ length: 22 }, (_, i) =>
      <i key={i} style={{ left: (i * 43 % 99) + '%', top: (i * 73 % 90 + 10) + '%', animationDelay: -i * .71 + 's' }}/>)}</div>
    {!compact && <><h1><Logo /></h1><div className="cr-tag">Покажи без слов</div></>}
  </div>
}
