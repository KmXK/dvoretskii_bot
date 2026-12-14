// Original cut-paper skyline. All motion is decorative.
export default function Poster({ compact = false }) {
  return (
    <svg className="spy-poster" viewBox="0 0 400 260" aria-hidden="true">
      <defs>
        <linearGradient id="spy-sun" x2="0" y2="1">
          <stop stopColor="var(--color-gold)" />
          <stop offset="1" stopColor="var(--color-gold-2)" />
        </linearGradient>
        <pattern id="spy-grid" width="12" height="15" patternUnits="userSpaceOnUse">
          <path fill="var(--color-gold)" d="M1 1h3v7H1z" opacity=".48" />
        </pattern>
        <linearGradient id="spy-edge">
          <stop stopColor="var(--color-black)" />
          <stop offset="1" stopColor="var(--color-slate-800)" />
        </linearGradient>
      </defs>
      <g transform={compact ? 'translate(-45 0)' : ''}>
        <circle cx="238" cy="135" r="115" fill="url(#spy-sun)" />
        <g fill="none" stroke="var(--color-gold)">
          <circle cx="238" cy="135" r="127" opacity=".34" />
          <circle className="spy-orbit" cx="238" cy="135" r="134" strokeDasharray="1 9" strokeWidth="4" opacity=".58" />
        </g>
        <g fill="var(--color-slate-900)">
          <path opacity=".36" d="M0 170h91v-42h30v19h20v-37h25v-6h23v54h103v-43h22v24h15v-16h18v-22h53v159H0z" />
          <path d="M0 149h53V97h19V82h3v15h7v77h24v-34h23v-13h6v-21h2v21h7v13h10v45h10v-24h22v99H0zM286 196h27v-47h31V89h9v-9h8V53h2v27h9v9h5v61h23v110H286z" />
          <path fill="url(#spy-grid)" d="M55 108h22v90H55zM115 145h36v62h-36zM350 99h24v82h-24zM317 156h18v39h-18z" />
          <path d="M0 260v-73h40v28h22v-33h47v25h42v53zm310 0v-70h47v24h29V110h14v150z" fill="var(--color-black)" />
        </g>
        <g fill="var(--color-black)">
          <path d="m202 102 6 30 9 10-2 26 54-3-7-27 4-9 5-15-6-27z" />
          <path d="m191 145 38 14 66-32-12 32 41 18 42 83H92l34-61 68-30-13-30z" />
          <path fill="url(#spy-edge)" d="m180 176-44 27-27 57h96l-28-51 26-11zm101-10 38 18 34 76h-77l22-70-25-3z" />
          <path fill="var(--color-slate-700)" d="m181 139 39 22 17 75zm57 35 57-47-51 83z" />
          <path fill="var(--color-gold)" d="m201 107 29 9-17 1zm66-3-22 10 14-1zm-61 20 8 14 8 6-7-2zm63-7-7 15-2-4z" />
          <path d="M182 91 199 48Q202 42 213 45l21 6 32-2q8 1 10 8l7 39z" />
          <path fill="var(--color-slate-700)" d="m200 51-9 31 41-6-25-5zm-13 30 94 6 2 10-101-6z" />
          <path d="M147 94q23-13 97-6 55 5 78 22l-58-4-74-3z" />
          <path fill="var(--color-gold)" d="m181 139 46 21-6 2zm114-12-52 47 5-9z" />
        </g>
      </g>
      {!compact && <g className="spy-rain" stroke="white" opacity=".16">
        {Array.from({ length: 44 }, (_, i) =>
          <path key={i} d={`M${(i * 73) % 416} ${(i * 49) % 340 - 80}l-9 24`} />)}
      </g>}
    </svg>
  )
}
