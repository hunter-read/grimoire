import type { ReactNode } from 'react'
import type { SpinnerVariant } from './spinnerVariants'

/* The drawings share a 48x48 box. `sp-*` classes are in spinner.css: sp-fill,
   sp-dim, sp-bright and sp-dot colour a shape, the rest move it. At rest, which
   is all reduced motion shows, each one is a finished picture. */

const PAGE = 'M24 14C29 10 36 9 42 11V36C36 34 29 34 24 38Z'

/** An open book turning one page, bold enough to read at 11px. */
export const SMALL_BOOK = (
  <g strokeWidth="4">
    <path d="M24 13C18 8 11 8 4 10V38C11 36 18 36 24 41C30 36 37 36 44 38V10C37 8 30 8 24 13Z" />
    <path
      className="sp-bright sp-leaf sp-leaf-small"
      d="M24 13C30 8 37 8 44 10V38C37 36 30 36 24 41Z"
    />
    <path d="M24 13V41" />
  </g>
)

const book = (
  <>
    <path className="sp-dim" d="M3 15V41C11 38 19 38 24 42C29 38 37 38 45 41V15" />
    <path
      className="sp-fill"
      d="M24 14C19 10 12 9 6 11V36C12 34 19 34 24 38C29 34 36 34 42 36V11C36 9 29 10 24 14Z"
    />
    <path className="sp-fill sp-leaf" style={{ animationDelay: '0.6s' }} d={PAGE} />
    <path className="sp-fill sp-leaf" style={{ animationDelay: '0.3s' }} d={PAGE} />
    <path className="sp-fill sp-leaf" d={PAGE} />
    <path d="M24 14V38" />
  </>
)

const MOTES = [
  { x: 15, r: 1.1, delay: '0s' },
  { x: 31, r: 1.3, delay: '0.5s' },
  { x: 22, r: 1, delay: '0.95s' },
  { x: 36, r: 1, delay: '1.25s' },
]

const spell = (
  <>
    <circle className="sp-rune" cx="24" cy="17" r="14" pathLength="48" strokeDasharray="5 3" />
    <circle className="sp-dim" cx="24" cy="17" r="10.5" strokeWidth="1" />
    <path
      className="sp-bright sp-star"
      pathLength="1"
      d="M24 7.5L29.6 24.7L15 14.1H33L18.4 24.7Z"
      strokeWidth="1.3"
    />
    {MOTES.map(({ x, r, delay }) => (
      <circle
        key={x}
        className="sp-dot sp-mote"
        style={{ animationDelay: delay }}
        cx={x}
        cy="37"
        r={r}
      />
    ))}
    <path
      className="sp-fill"
      d="M24 39C18 35 11 35 4 37V45C11 43 18 43 24 46.5C30 43 37 43 44 45V37C37 35 30 35 24 39ZM24 39V46.5"
    />
  </>
)

const sword = (
  <g className="sp-sword">
    <path className="sp-fill" d="M9 33V9L11 5L13 9V33Z" />
    <path d="M6 33H16M11 33V40" />
    <circle className="sp-dot" cx="11" cy="41.5" r="1.7" />
  </g>
)

const swords = (
  <>
    <g transform="translate(48 0) scale(-1 1)">{sword}</g>
    {sword}
    <path
      className="sp-bright sp-spark"
      d="M24 17V9M18 20L12 15M30 20L36 15M16 26H9M32 26H39M24 33V39"
    />
  </>
)

const map = (
  <>
    <path className="sp-fill" d="M4 11L17 7L31 11L44 7V37L31 41L17 37L4 41Z" />
    <path className="sp-dim" d="M17 7V37M31 11V41" strokeWidth="1" />
    <path className="sp-ink" pathLength="1" d="M7 21L11 14L13 17.5L15 15L19 21" />
    <path
      className="sp-dim sp-ink"
      style={{ animationDelay: '0.35s' }}
      pathLength="1"
      d="M22 10C20 15 28 17 25 22C22 27 30 30 27 38"
    />
    <path
      className="sp-ink"
      style={{ animationDelay: '0.7s' }}
      pathLength="1"
      d="M34 34V31H36V29H39V31H41V33"
    />
    <path
      className="sp-bright sp-trail"
      strokeDasharray="2.2 3"
      d="M9 34C13 27 18 32 23 27C28 22 31 26 37 17"
    />
    <path
      className="sp-bright sp-cross"
      strokeWidth="2.2"
      d="M34.5 14.5L39.5 19.5M39.5 14.5L34.5 19.5"
    />
  </>
)

const token = (
  <>
    <path className="sp-dim sp-square" d="M4 11V4H11M37 4H44V11M44 37V44H37M11 44H4V37" />
    <g className="sp-coin">
      <circle className="sp-fill" cx="24" cy="24" r="17" />
      <circle className="sp-dim" cx="24" cy="24" r="13.5" strokeWidth="1" />
      <circle className="sp-bright" cx="24" cy="19.5" r="4.5" />
      <path className="sp-bright" d="M15.5 32.5C16 25.5 32 25.5 32.5 32.5" />
    </g>
  </>
)

const audio = (
  <>
    <g className="sp-lute">
      <g transform="rotate(38 20 32)">
        <path
          className="sp-fill"
          d="M20 20C22 25 30 27 30 35C30 41 26 44 20 44C14 44 10 41 10 35C10 27 18 25 20 20Z"
        />
        <path className="sp-fill" d="M18.5 23V5H21.5V23" />
        <path d="M18 5L17 0H23L22 5ZM15 40H25" />
        <circle className="sp-dim" cx="20" cy="33" r="3.2" />
        <path className="sp-dim" d="M20 5V40" strokeWidth="1" />
      </g>
    </g>
    <g className="sp-note">
      <path className="sp-bright" d="M13 17V8L18 6.5V10" />
      <circle className="sp-dot" cx="11.3" cy="17" r="2" />
    </g>
    <g className="sp-note" style={{ animationDelay: '1.2s' }}>
      <path className="sp-bright" d="M41 30V21L45 20" />
      <circle className="sp-dot" cx="39.3" cy="30" r="2" />
    </g>
  </>
)

const model = (
  <>
    <ellipse className="sp-dim" cx="24" cy="42" rx="14" ry="3.2" />
    <g className="sp-print">
      <path className="sp-fill" d="M20 23L15 40C20 42 28 42 32 40L28 23Z" />
      <path className="sp-fill" d="M17 22C21 24 27 24 31 22L27 19L25 12L21 19Z" />
      <path className="sp-dim" d="M22 28L24 34L26 28" />
      <path d="M28 28L35 27M35 40V17" />
      <circle className="sp-dot" cx="35" cy="15" r="2" />
    </g>
    <g className="sp-nozzle">
      <path className="sp-fill sp-bright sp-nozzle-sweep" d="M-3.5 -8H3.5V-4L0 0L-3.5 -4Z" />
    </g>
  </>
)

const d20 = (
  <g className="sp-hop">
    <g className="sp-roll">
      <path className="sp-fill" d="M24 5L40.5 14.5V33.5L24 43L7.5 33.5V14.5Z" />
      <path d="M24 14L33 30H15Z" />
      <path
        className="sp-dim"
        strokeWidth="1.2"
        d="M24 5V14M7.5 14.5L24 14L40.5 14.5L33 30L40.5 33.5M7.5 14.5L15 30L7.5 33.5M15 30L24 43L33 30"
      />
    </g>
  </g>
)

/** Pip positions as [column, row] steps from the centre of a face. */
type Pips = [number, number][]
const TWO: Pips = [
  [-1, 1],
  [1, -1],
]
const THREE: Pips = [...TWO, [0, 0]]
const FIVE: Pips = [...THREE, [-1, -1], [1, 1]]
const SIX: Pips = [...TWO, [-1, -1], [1, 1], [-1, 0], [1, 0]]

function die(x: number, faces: [Pips, Pips], delay: string) {
  const style = { animationDelay: delay }
  return (
    <g className="sp-die" style={style}>
      <g
        className={x < 24 ? 'sp-tumble sp-tumble-left' : 'sp-tumble sp-tumble-right'}
        style={style}
      >
        <rect className="sp-fill" x={x - 8} y="23" width="16" height="16" rx="3" />
        {faces.map((pips, i) => (
          <g key={i} className={i ? 'sp-face-b' : 'sp-face-a'} style={style}>
            {pips.map(([col, row]) => (
              <circle
                key={`${col},${row}`}
                className="sp-dot"
                cx={x + col * 4.5}
                cy={31 + row * 4.5}
                r="1.6"
              />
            ))}
          </g>
        ))}
      </g>
    </g>
  )
}

const d6 = (
  <>
    {die(14, [FIVE, TWO], '0s')}
    {die(35, [THREE, SIX], '0.14s')}
  </>
)

export const SPINNER_ART: Record<SpinnerVariant, ReactNode> = {
  book,
  spell,
  swords,
  map,
  token,
  audio,
  model,
  d20,
  d6,
}
