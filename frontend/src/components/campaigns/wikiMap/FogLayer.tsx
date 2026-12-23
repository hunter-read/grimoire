import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent,
  type PointerEvent,
} from 'react'
import { useTranslation } from 'react-i18next'
import {
  allCells,
  brushCells,
  cellAt,
  cellKey,
  cellsPath,
  keyCell,
  strokeCells,
  type Cell,
  type FogGrid,
  type Point,
} from './fogGeometry'
import { toFraction } from './mapGeometry'

export type FogTool = 'reveal' | 'hide' | 'move'

interface FogLayerProps {
  grid: FogGrid
  /** The picture's height over its width. */
  aspect: number
  revealed: ReadonlySet<string>
  /** Working on the fog: the grid shows, and the tool paints. */
  working: boolean
  tool: FogTool
  /** How many cells the brush reaches beyond the one under the pointer. */
  reach: number
  onPaint: (cells: Cell[], tool: 'reveal' | 'hide') => void
  /** The stroke is over: time to save it. */
  onStrokeEnd: () => void
  /** It turned out not to be one: take it back. */
  onStrokeDrop: () => void
}

/**
 * A GM's view of a map page's fog: what players can't see is dimmed, not
 * covered. While it is being worked on, dragging over the map reveals or hides
 * cells; from the keyboard, the arrow keys move between cells and Space paints.
 */
export default function FogLayer({
  grid,
  aspect,
  revealed,
  working,
  tool,
  reach,
  onPaint,
  onStrokeEnd,
  onStrokeDrop,
}: FogLayerProps) {
  const { t } = useTranslation()
  const layer = useRef<HTMLDivElement>(null)
  const last = useRef<Point | null>(null)
  // The finger or button that is painting. Others are ignored.
  const pointer = useRef<number | null>(null)
  const [at, setAt] = useState<Cell | null>(null)
  const [focused, setFocused] = useState(false)
  const painting = working && tool !== 'move'

  const hidden = useMemo(
    () => `M0 0H1V${aspect}H0Z${cellsPath(grid, [...revealed].map(keyCell))}`,
    [grid, aspect, revealed]
  )
  const cells = useMemo(() => (working ? allCells(grid, aspect) : []), [grid, aspect, working])
  const lines = useMemo(() => cellsPath(grid, cells), [grid, cells])
  const onPicture = useMemo(() => new Set(cells.map(cellKey)), [cells])
  // Read out counting from the picture's corner; the grid may start outside it.
  const first = useMemo(
    () => [0, 1].map((side) => cells.reduce((low, cell) => Math.min(low, cell[side]), Infinity)),
    [cells]
  )

  // Painting can stop with the button still down: Done pressed with another
  // finger, say, or another page opened. What was painted is saved all the same.
  const finish = useRef(onStrokeEnd)
  finish.current = onStrokeEnd
  useEffect(
    () => () => {
      pointer.current = null
      if (!last.current) return
      last.current = null
      finish.current()
    },
    [painting]
  )

  const pointAt = (e: PointerEvent): Point => {
    const f = toFraction(e.clientX, e.clientY, layer.current!.getBoundingClientRect())
    return { x: f.x, y: f.y * aspect }
  }
  const paint = (from: Point, to: Point) => {
    if (tool !== 'move') onPaint(strokeCells(grid, from, to, reach), tool)
  }

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return
    // The canvas would pan the map with it.
    e.stopPropagation()
    if (pointer.current !== null) {
      // A second finger: they meant to zoom, not to show players that strip.
      if (e.pointerId !== pointer.current && last.current) {
        last.current = null
        onStrokeDrop()
      }
      return
    }
    pointer.current = e.pointerId
    e.currentTarget.setPointerCapture?.(e.pointerId)
    last.current = pointAt(e)
    paint(last.current, last.current)
  }
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    if (pointer.current !== null && e.pointerId !== pointer.current) return
    const point = pointAt(e)
    const cell = cellAt(grid, point)
    if (!at || cellKey(at) !== cellKey(cell)) setAt(cell)
    if (!last.current) return
    e.stopPropagation()
    paint(last.current, point)
    last.current = point
  }
  const endStroke = (e: PointerEvent<HTMLDivElement>) => {
    if (e.pointerId !== pointer.current) return
    pointer.current = null
    if (!last.current) return
    last.current = null
    onStrokeEnd()
  }

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const current = at ?? cellAt(grid, { x: 0.5, y: aspect / 2 })
    const move = ARROWS[e.key]
    if (move) {
      e.preventDefault()
      const next: Cell = [current[0] + move[0], current[1] + move[1]]
      if (onPicture.has(cellKey(next))) setAt(next)
    } else if (e.key === ' ' || e.key === 'Enter') {
      e.preventDefault()
      if (tool === 'move') return
      setAt(current)
      onPaint(brushCells(grid, current, reach), tool)
      onStrokeEnd()
    }
  }

  const svg = (
    <svg
      viewBox={`0 0 1 ${aspect}`}
      preserveAspectRatio="none"
      aria-hidden="true"
      style={{ position: 'absolute', inset: 0, width: '100%', height: '100%' }}
    >
      <path d={hidden} fillRule="evenodd" fill="#000" opacity={working ? 0.6 : 0.4} />
      {lines && (
        <path
          d={lines}
          fill="none"
          stroke="#fff"
          strokeOpacity={0.35}
          strokeWidth={1}
          vectorEffect="non-scaling-stroke"
        />
      )}
      {painting && at && (
        <path
          d={cellsPath(grid, brushCells(grid, at, reach))}
          fill="none"
          stroke="var(--gold)"
          strokeWidth={focused ? 3 : 2}
          vectorEffect="non-scaling-stroke"
        />
      )}
    </svg>
  )

  if (!painting) {
    return (
      <div data-testid="fog-layer" style={{ ...cover, pointerEvents: 'none' }}>
        {svg}
      </div>
    )
  }
  return (
    <div
      ref={layer}
      data-testid="fog-layer"
      role="application"
      tabIndex={0}
      aria-label={t('wikiMap.fog.paintArea')}
      aria-description={t('wikiMap.fog.paintHint')}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={endStroke}
      onPointerCancel={endStroke}
      onPointerLeave={() => !last.current && !focused && setAt(null)}
      onKeyDown={onKeyDown}
      onFocus={() => {
        setFocused(true)
        setAt((cell) => cell ?? cellAt(grid, { x: 0.5, y: aspect / 2 }))
      }}
      onBlur={() => setFocused(false)}
      // Over the pins, which would otherwise be opened by painting across them.
      style={{ ...cover, zIndex: 4, cursor: 'crosshair', touchAction: 'none' }}
    >
      {svg}
      <span role="status" className="sr-only">
        {focused &&
          at &&
          t(revealed.has(cellKey(at)) ? 'wikiMap.fog.cellRevealed' : 'wikiMap.fog.cellHidden', {
            column: at[0] - first[0] + 1,
            row: at[1] - first[1] + 1,
          })}
      </span>
    </div>
  )
}

const ARROWS: Record<string, Cell> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
}

const cover: CSSProperties = { position: 'absolute', inset: 0, zIndex: 1 }
