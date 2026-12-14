// Lettering and speech bubbles use the same heavy outlines as the deck covers.
export function Logo() {
  const logo = 'M5 89 35 9H68L80 89H54L53 73H35L30 89ZM42 54H52L51 31ZM82 69Q96 72 97 48L101 26H156L151 89H127L130 45H122L120 61Q117 94 82 90ZM164 26H187L184 56L202 26H225L220 89H197L200 59L182 89H159ZM276 26H298L293 89H271L272 83C249 103 224 87 229 55C232 29 254 15 275 32ZM273 57C275 41 254 41 253 58C252 75 272 73 273 57ZM366 44L344 51C339 39 326 46 326 59C325 72 338 75 345 64L364 73C350 103 297 95 302 57C306 19 353 12 366 44Z'
  return <svg viewBox="-4 0 390 112" aria-hidden="true">
    <g transform="translate(0 11) rotate(-3)" fillRule="evenodd" stroke="var(--a-ink)" strokeWidth="8" strokeLinejoin="round">
      <path d={logo} transform="translate(2 7)" fill="var(--color-gold-2)" />
      <path d={logo} fill="white" paintOrder="stroke" />
    </g>
  </svg>
}

export function Bubbles() {
  return <svg className="al-art" viewBox="0 0 460 272" aria-hidden="true" fill="none">
    <defs>
      <pattern id="al-dots" width="7" height="7" patternUnits="userSpaceOnUse">
        <circle cx="2" cy="2" r="1.6" fill="var(--a-ink)" opacity=".28" />
      </pattern>
      <path id="al-star" d="M0 -19 Q1 -2 16 0 Q1 2 0 19 Q-1 2 -16 0 Q-1 -2 0 -19Z" />
    </defs>
    <g fill="white">
      <use href="#al-star" x="85" y="52" />
      <use href="#al-star" x="422" y="144" />
      <use href="#al-star" x="218" y="223" />
      <use href="#al-star" x="390" y="34" />
    </g>
    <g stroke="var(--a-ink)" strokeWidth="5" strokeLinecap="round" strokeLinejoin="round">
      <path fill="var(--a-sun)" d="M46 74L8 108L36 111L23 141L72 100L44 97Z" />
      <g transform="translate(18 -2) rotate(12 315 102)" className="al-float">
        <path strokeWidth="8" d="M341 150Q353 186 388 184M316 158Q335 212 297 212M373 104Q406 112 407 84" />
        <path fill="white" d="M398 92Q382 78 394 72Q401 69 401 78Q395 52 406 54Q413 54 412 70Q422 50 429 57Q435 62 423 76Q438 66 440 76Q440 89 416 95Z" />
        <path fill="var(--color-rose-400)" d="M382 195L380 174Q396 172 400 182Q426 152 431 183L421 199Z M301 201L301 223L253 225Q252 201 275 206L283 197Z" />
        <path fill="white" d="M379 191L424 190L423 200L379 199Z M251 218H302V226H251Z" />
        <path fill="var(--a-mint)" d="M271 35Q254 38 242 56L221 40L232 81C209 176 360 202 386 119C407 55 335 13 271 35Z" />
        <path fill="url(#al-dots)" stroke="none" d="M249 126Q344 183 386 98C378 187 268 165 249 126Z" />
        <g fill="white">
          <ellipse cx="288" cy="83" rx="22" ry="31" />
          <ellipse cx="332" cy="81" rx="22" ry="31" />
        </g>
        <g fill="var(--a-ink)">
          <ellipse cx="279" cy="88" rx="7" ry="14" /><ellipse cx="323" cy="87" rx="7" ry="14" />
          <ellipse cx="304" cy="134" rx="11" ry="13" />
        </g>
        <path d="M268 46Q276 36 286 39M332 38Q342 35 349 44M355 109L351 117M364 110L360 118" />
      </g>
      <g transform="rotate(-12 158 145)">
        <path strokeWidth="9" d="M115 188Q114 246 68 223M172 193Q190 228 167 248M96 143Q68 134 50 160M228 149Q253 196 275 194" />
        <path fill="white" d="M65 162Q70 145 50 149Q21 144 25 156L35 160Q14 158 19 170L34 171Q17 181 28 186L44 179Q38 196 51 191L67 170Z" />
        <path fill="white" transform="translate(-3 46)" d="M267 147Q254 119 269 121L279 131Q275 108 286 111L295 131Q307 118 310 131Q307 152 282 160Z" />
        <path fill="var(--color-rose-400)" d="M80 213L66 234L24 206Q34 179 57 205L67 204Z M152 238L176 237L188 248Q218 241 216 266L151 265Z" />
        <path fill="white" d="M27 198L71 228L65 237L20 207Z M150 259L217 258V268H149Z" />
        <path d="M53 211L59 203M62 216L69 209M187 245L189 253M197 245L198 253" strokeWidth="3" />
        <path fill="var(--a-sun)" d="M91 68Q60 74 61 113L64 159Q66 195 103 196H203Q241 196 246 162L247 124L275 111L246 100Q243 65 209 65Z" />
        <path stroke="none" fill="url(#al-dots)" d="M66 159Q87 182 124 181H192Q234 182 245 149Q244 194 204 194H104Q72 193 66 159Z" />
        <path d="M89 85Q80 87 79 102" stroke="white" strokeWidth="7" />
        <path d="M105 123L125 113L106 101M204 100L185 114L206 123" strokeWidth="8" />
        <path fill="var(--a-ink)" d="M118 140Q154 149 194 139Q190 178 156 177Q128 179 118 140Z" />
        <path fill="var(--color-rose-400)" d="M135 170Q151 150 179 170Q160 185 135 170Z" strokeWidth="3" />
        <path d="M93 133L88 141M103 134L99 142M209 134L205 142M218 134L214 142" strokeWidth="3" />
      </g>
      <path fill="var(--a-sun)" d="M153 35L151 4L174 33L187 8L191 44Z" />
      <path stroke="white" d="M398 224L415 235M392 235L400 251M408 211L433 214" />
    </g>
  </svg>
}

export function Cover({ id }) {
  const shapes = {
    warmup: <>
      <path fill="var(--color-rose-400)" d="M53 5 65 34 95 40 70 62 73 93 47 76 16 87 25 57 5 32 38 32Z" />
      <path d="M39 44V51M58 44V51M39 60Q47 72 57 60" />
      <path stroke="white" d="M21 39L31 40M52 19L55 26" />
    </>,
    party: <>
      <path fill="var(--a-sun)" d="M15 88L34 25Q83 29 79 68Z" />
      <path fill="var(--color-rose-400)" d="M27 50Q42 55 51 77L38 82Q33 69 23 66Z" />
      <ellipse cx="57" cy="46" rx="31" ry="12" transform="rotate(44 57 46)" fill="var(--a-ink)" />
      <path stroke="white" d="M50 41Q40 13 61 16T75 6M62 52Q84 36 93 46" />
      <path stroke="var(--a-mint)" d="M57 49L84 21M15 27L9 18M88 77L92 82" strokeWidth="7" />
    </>,
    cinema: <>
      <path fill="white" d="M10 22L83 5 87 24 14 42Z" />
      <path fill="var(--a-ink)" d="M20 21L36 35 47 32 31 18ZM54 13 69 27 80 25 65 11Z" />
      <rect x="14" y="42" width="76" height="48" rx="6" fill="var(--color-indigo)" />
      <path fill="white" d="M44 52L68 66 44 80Z" />
    </>,
    trip: <>
      <circle cx="46" cy="51" r="39" fill="var(--color-sky-400)" />
      <path fill="var(--a-mint)" d="M9 39L28 38 35 48 30 55 44 60 40 76 30 78 29 86Q2 71 9 39ZM40 13L46 27 36 31 24 20Q31 14 40 13ZM72 25 55 36 55 49 68 53 73 72 84 54Q88 34 72 25Z" />
      <path fill="white" d="M25 51L32 46 42 47 53 38 33 23 42 19 68 27Q94 4 95 17Q95 24 78 37L80 63 72 70 63 47 49 55 47 67 41 70 37 59Z" />
    </>,
    net: <>
      <rect x="5" y="15" rx="13" width="77" height="49" fill="white" />
      <path fill="white" d="M21 61V79L40 61" />
      <path d="M22 39H23M41 39H42M60 39H61" strokeWidth="10" />
      <path fill="var(--a-sun)" d="M49 49L95 63 78 70 89 85 77 94 67 77 57 90Z" />
    </>,
    tech: <>
      <path d="M10 31H90M10 50H90M10 69H90M31 10V90M50 10V90M69 10V90" strokeWidth="7" />
      <rect x="18" y="18" width="64" height="64" rx="10" fill="var(--a-mint)" />
      <rect x="29" y="29" width="42" height="42" rx="6" fill="var(--a-ink)" />
      <path d="M53 32L35 53H47L44 68 64 45H51Z" fill="var(--a-sun)" stroke="none" />
    </>,
    music: <>
      <path d="M28 34L84 17V33L41 46V77L28 80Z" fill="var(--color-rose-400)" />
      <path d="M72 38V68H84V30Z" fill="var(--color-rose-400)" />
      <ellipse cx="25" cy="78" rx="17" ry="12" fill="white" />
      <ellipse cx="68" cy="68" rx="17" ry="12" fill="white" />
      <path d="M8 25H19M13 19V31M55 8V17M50 12H60" />
    </>,
    memes: <>
      <path d="M11 45L12 12 37 26Q51 22 64 25L88 11 89 47C103 108 -4 105 11 45Z" fill="var(--a-sun)" />
      <path d="M9 39H91L84 55H61L54 44H46L39 55H16Z" fill="var(--a-ink)" />
      <path d="M23 44L27 49M69 44L73 49" stroke="white" />
      <path d="M37 67Q46 73 50 62Q54 73 63 67M12 62L3 60M12 69L4 73M86 62L97 60M86 70L96 74" />
    </>,
    adult: <>
      <path d="M20 20L76 9Q84 7 87 18L96 74 40 86Z" fill="var(--a-ink)" />
      <rect x="12" y="10" width="64" height="80" rx="9" fill="white" />
      <path d="M44 70C-4 35 33 18 44 38C56 18 93 35 44 70Z" fill="var(--color-rose-500)" />
    </>,
    food: <>
      <path fill="var(--a-sun)" d="M7 25Q46 1 92 25L50 93Z" />
      <path fill="var(--color-orange-400)" d="M10 36Q47 15 89 36L96 23Q50 -2 4 22Z" />
      <g fill="var(--color-rose-500)">
        <circle cx="40" cy="42" r="8" /><circle cx="68" cy="40" r="7" />
        <circle cx="51" cy="65" r="6" />
      </g>
      <path stroke="white" d="M19 22L29 19M74 20L82 23" />
    </>,
    nature: <>
      <path fill="var(--color-orange-400)" d="M21 51Q7 39 9 8Q28 9 42 27Q52 24 61 27Q74 9 94 8Q96 33 82 48L95 62Q80 82 50 91Q19 81 6 62Z" />
      <path fill="white" d="M6 62Q31 54 50 80Q68 54 95 62Q81 83 50 91Q18 81 6 62Z" />
      <path fill="var(--a-ink)" d="M43 76H57Q50 90 43 76Z" />
      <path d="M27 50Q33 41 39 50M63 50Q69 41 75 50M20 22L28 30M80 22L73 30" />
    </>,
    sport: <>
      <circle cx="49" cy="52" r="42" fill="white" />
      <path fill="var(--a-ink)" d="M32 44L50 32 67 46 58 65 37 63Z M34 14Q49 6 66 14L51 20Z M9 42L19 52 13 71Q5 57 9 42Z M89 42L80 50 87 69Q94 55 89 42Z M27 86L31 78 46 92Z M72 87L67 80 54 93Z" />
      <path d="M50 33V17M34 46L17 53M66 46L82 51M37 63L31 79M58 65L67 81" />
    </>,
    idioms: <>
      <path fill="white" d="M8 16Q8 8 20 8H78Q91 8 91 19V62Q91 73 79 73H63L35 94 39 73H20Q8 73 8 62Z" />
      <path fill="var(--color-indigo)" d="M20 27H43V46L30 59H20L30 45H20ZM56 27H79V46L66 59H56L66 45H56Z" />
    </>,
    expert: <>
      <path fill="var(--a-sun)" d="M35 72Q33 60 23 50C-8 1 98 -16 83 44Q81 51 69 61L65 74Z" />
      <path d="M43 69L35 39 48 46 60 35 58 69" />
      <path fill="white" d="M33 69H67L63 86 55 93H44L36 86Z" />
      <path d="M38 79H61M7 56L2 60M90 59L97 65" />
    </>,
  }
  return <svg viewBox="0 0 100 100" className="al-cover" aria-hidden="true" fill="none" stroke="var(--a-ink)" strokeWidth="4.3" strokeLinejoin="round" strokeLinecap="round">
    {shapes[id] || <><rect x="18" y="8" width="64" height="84" rx="9" fill="white" /><path d="M32 29H68M32 46H68M32 63H53" /></>}
  </svg>
}
