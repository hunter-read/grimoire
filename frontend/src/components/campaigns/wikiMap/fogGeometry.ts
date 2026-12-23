/**
 * The grid of a map page's fog (issue #138), as a GM reveals it.
 *
 * The same sums as `backend/services/campaigns/map_fog.py`, which draws what
 * players see; the two must agree. Lengths are fractions of the picture's
 * *width*, across and down, so `aspect` (height over width) is the bottom edge.
 */
import type { Schema } from '../../../api'

export type WikiFog = Schema<'WikiMapFogOut'>
export type FogGrid = Pick<WikiFog, 'shape' | 'size' | 'offset_x' | 'offset_y'>
/** `[column, row]` */
export type Cell = [number, number]
export type Point = { x: number; y: number }

export const FOG_SHAPES = ['hex', 'hex_flat', 'square'] as const
const ROW = Math.sqrt(3) / 2

/** How many cells fit across the map; `size` is one over it. */
export const MIN_ACROSS = 2
const MAX_ACROSS = 80
// What the server keeps for one map (MAX_CELLS), with room for the cells along the edges.
const MOST_CELLS = 16_000

/** The finest grid for a picture: a tall one takes more cells for the same width. */
export const maxAcross = (aspect: number) =>
  Math.max(MIN_ACROSS, Math.min(MAX_ACROSS, Math.floor(Math.sqrt((MOST_CELLS * ROW) / aspect))))
export const DEFAULT_GRID: FogGrid = { shape: 'hex', size: 0.05, offset_x: 0, offset_y: 0 }

const RADIUS = 1 / Math.sqrt(3)

export const cellKey = (cell: Cell) => cell.join(',')
export const keyCell = (key: string) => key.split(',').map(Number) as Cell

export function cellCentre(grid: FogGrid, [column, row]: Cell): Point {
  let x = column
  let y = row
  if (grid.shape === 'hex') {
    x = column + (row % 2 ? 0.5 : 0)
    y = row * ROW
  } else if (grid.shape === 'hex_flat') {
    x = column * ROW
    y = row + (column % 2 ? 0.5 : 0)
  }
  return { x: grid.offset_x + x * grid.size, y: grid.offset_y + y * grid.size }
}

/** The cell holding a point: the one whose middle is nearest. */
export function cellAt(grid: FogGrid, at: Point): Cell {
  const u = (at.x - grid.offset_x) / grid.size / (grid.shape === 'hex_flat' ? ROW : 1)
  const v = (at.y - grid.offset_y) / grid.size / (grid.shape === 'hex' ? ROW : 1)
  const near: Cell = [Math.floor(u + 0.5), Math.floor(v + 0.5)]
  if (grid.shape === 'square') return near
  let best = near
  let closest = Infinity
  for (let across = -1; across <= 1; across++) {
    for (let down = -1; down <= 1; down++) {
      const cell: Cell = [near[0] + across, near[1] + down]
      const c = cellCentre(grid, cell)
      const distance = Math.hypot(c.x - at.x, c.y - at.y)
      if (distance < closest) {
        best = cell
        closest = distance
      }
    }
  }
  return best
}

export function cellCorners(grid: FogGrid, cell: Cell): Point[] {
  const { x, y } = cellCentre(grid, cell)
  if (grid.shape === 'square') {
    const h = grid.size / 2
    return [
      { x: x - h, y: y - h },
      { x: x + h, y: y - h },
      { x: x + h, y: y + h },
      { x: x - h, y: y + h },
    ]
  }
  const turn = grid.shape === 'hex' ? Math.PI / 6 : 0
  return Array.from({ length: 6 }, (_, k) => ({
    x: x + grid.size * RADIUS * Math.cos(turn + (k * Math.PI) / 3),
    y: y + grid.size * RADIUS * Math.sin(turn + (k * Math.PI) / 3),
  }))
}

/** Every cell that covers any of the picture. */
export function allCells(grid: FogGrid, aspect: number): Cell[] {
  const across = grid.size * (grid.shape === 'hex_flat' ? ROW : 1)
  const down = grid.size * (grid.shape === 'hex' ? ROW : 1)
  const span = (from: number, to: number, step: number, offset: number) =>
    [Math.floor((from - offset) / step) - 1, Math.ceil((to - offset) / step) + 1] as const
  const [left, right] = span(0, 1, across, grid.offset_x)
  const [top, bottom] = span(0, aspect, down, grid.offset_y)
  const cells: Cell[] = []
  for (let row = top; row <= bottom; row++) {
    for (let column = left; column <= right; column++) {
      const corners = cellCorners(grid, [column, row])
      const xs = corners.map((c) => c.x)
      const ys = corners.map((c) => c.y)
      const inside =
        Math.max(...xs) > EDGE &&
        Math.min(...xs) < 1 - EDGE &&
        Math.max(...ys) > EDGE &&
        Math.min(...ys) < aspect - EDGE
      if (inside) cells.push([column, row])
    }
  }
  return cells
}
// Touching the picture's edge is not covering any of it.
const EDGE = 1e-6

/** The cells a brush `reach` cells wide on every side covers around `cell`. */
export function brushCells(grid: FogGrid, cell: Cell, reach: number): Cell[] {
  if (!reach) return [cell]
  const middle = cellCentre(grid, cell)
  const cells: Cell[] = []
  for (let down = -reach - 1; down <= reach + 1; down++) {
    for (let across = -reach - 1; across <= reach + 1; across++) {
      const near: Cell = [cell[0] + across, cell[1] + down]
      const c = cellCentre(grid, near)
      if (Math.hypot(c.x - middle.x, c.y - middle.y) <= (reach + 0.05) * grid.size) {
        cells.push(near)
      }
    }
  }
  return cells
}

/** The cells a stroke from one point to the next passes over, brush and all. */
export function strokeCells(grid: FogGrid, from: Point, to: Point, reach: number): Cell[] {
  const steps = Math.max(1, Math.ceil(Math.hypot(to.x - from.x, to.y - from.y) / (grid.size / 3)))
  const seen = new Map<string, Cell>()
  for (let i = 0; i <= steps; i++) {
    const at = {
      x: from.x + ((to.x - from.x) * i) / steps,
      y: from.y + ((to.y - from.y) * i) / steps,
    }
    for (const cell of brushCells(grid, cellAt(grid, at), reach)) seen.set(cellKey(cell), cell)
  }
  return [...seen.values()]
}

const round = (n: number) => Math.round(n * 1e5) / 1e5

/** Outlines of `cells` as one SVG path, in a box 1 wide and `aspect` high. */
export const cellsPath = (grid: FogGrid, cells: Iterable<Cell>) =>
  Array.from(
    cells,
    (cell) =>
      `M${cellCorners(grid, cell)
        .map((c) => `${round(c.x)} ${round(c.y)}`)
        .join('L')}Z`
  ).join('')
