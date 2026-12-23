import { describe, it, expect } from 'vitest'
import {
  allCells,
  brushCells,
  cellAt,
  cellCentre,
  cellCorners,
  cellKey,
  cellsPath,
  FOG_SHAPES,
  keyCell,
  maxAcross,
  strokeCells,
  type Cell,
  type FogGrid,
} from './fogGeometry'

const grid = (over: Partial<FogGrid> = {}): FogGrid => ({
  shape: 'hex',
  size: 0.07,
  offset_x: 0.013,
  offset_y: -0.02,
  ...over,
})

describe('fogGeometry', () => {
  // Worked out by backend/services/campaigns/map_fog.py, which hides the pins and
  // draws the players' picture. If these differ, a GM reveals the wrong cells.
  it.each<[FogGrid['shape'], number, number, number, number]>([
    ['hex', 0.01, 0.02, -1, 1],
    ['hex', 0.33, 0.41, 4, 7],
    ['hex', 0.5, 0.5, 7, 8],
    ['hex', 0.77, 0.12, 11, 2],
    ['hex', 0.985, 0.71, 14, 12],
    ['hex', 0.262, 0.099, 4, 2],
    ['hex_flat', 0.01, 0.02, 0, 1],
    ['hex_flat', 0.33, 0.41, 5, 6],
    ['hex_flat', 0.5, 0.5, 8, 7],
    ['hex_flat', 0.77, 0.12, 12, 2],
    ['hex_flat', 0.985, 0.71, 16, 10],
    ['hex_flat', 0.262, 0.099, 4, 2],
    ['square', 0.01, 0.02, 0, 1],
    ['square', 0.33, 0.41, 5, 6],
    ['square', 0.5, 0.5, 7, 7],
    ['square', 0.77, 0.12, 11, 2],
    ['square', 0.985, 0.71, 14, 10],
    ['square', 0.262, 0.099, 4, 2],
  ])('finds the cell the server does: %s at %d, %d', (shape, x, y, column, row) => {
    expect(cellAt(grid({ shape }), { x, y })).toEqual([column, row])
  })

  it.each(FOG_SHAPES)('puts the middle and corners of a cell in it: %s', (shape) => {
    const g = grid({ shape })
    for (const cell of [
      [0, 0],
      [3, 4],
      [4, 3],
      [-1, -3],
    ] as Cell[]) {
      const c = cellCentre(g, cell)
      expect(cellAt(g, c)).toEqual(cell)
      for (const corner of cellCorners(g, cell)) {
        const inside = {
          x: corner.x + (c.x - corner.x) * 0.05,
          y: corner.y + (c.y - corner.y) * 0.05,
        }
        expect(cellAt(g, inside)).toEqual(cell)
      }
    }
  })

  it.each(FOG_SHAPES)('covers the whole picture: %s', (shape) => {
    const g = grid({ shape, size: 0.2 })
    const keys = new Set(allCells(g, 0.6).map(cellKey))
    for (let x = 0.01; x < 1; x += 0.07) {
      for (let y = 0.01; y < 0.6; y += 0.07) expect(keys).toContain(cellKey(cellAt(g, { x, y })))
    }
  })

  it.each(FOG_SHAPES)('keeps the finest grid within what the server takes: %s', (shape) => {
    expect(maxAcross(1)).toBe(80)
    for (const aspect of [0.5, 1, 2, 4, 8]) {
      const size = 1 / maxAcross(aspect)
      expect(allCells(grid({ shape, size }), aspect).length).toBeLessThanOrEqual(20_000)
    }
  })

  it('counts only cells that cover some of the picture', () => {
    const g = grid({ shape: 'square', size: 0.5, offset_x: 0.25, offset_y: 0.25 })
    expect(allCells(g, 0.5)).toEqual([
      [0, 0],
      [1, 0],
    ])
  })

  it('widens the brush by whole rings', () => {
    expect(brushCells(grid(), [2, 2], 0)).toEqual([[2, 2]])
    expect(brushCells(grid(), [2, 2], 1)).toHaveLength(7)
    expect(brushCells(grid({ shape: 'hex_flat' }), [3, 2], 1)).toHaveLength(7)
    expect(brushCells(grid({ shape: 'square' }), [2, 2], 1)).toHaveLength(5)
  })

  it('leaves no gaps in a quick stroke', () => {
    const g = grid({ shape: 'square', size: 0.1, offset_x: 0.05, offset_y: 0.05 })
    const cells = strokeCells(g, { x: 0.05, y: 0.05 }, { x: 0.95, y: 0.05 }, 0)
    expect(cells.map(([column]) => column)).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 8, 9])
  })

  it('draws cells as one path, and reads its own keys', () => {
    const g = grid({ shape: 'square', size: 0.5, offset_x: 0.25, offset_y: 0.25 })
    expect(cellsPath(g, [[0, 0]])).toBe('M0 0L0.5 0L0.5 0.5L0 0.5Z')
    expect(keyCell(cellKey([-3, 12]))).toEqual([-3, 12])
  })
})
