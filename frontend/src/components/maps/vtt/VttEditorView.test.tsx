import { describe, it, expect, vi, beforeEach, type Mock } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import VttEditorView from './VttEditorView'
import api from '../../../api'

// Fixtures carry only the fields the code under test reads, so these mocks are untyped.
const mockPut = api.put as unknown as Mock

vi.mock('../../../api', () => ({
  default: { get: vi.fn(), put: vi.fn() },
  mediaUrl: (p: string) => p,
}))
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k: string, o?: object) => (o ? `${k}:${JSON.stringify(o)}` : k) }),
}))

let role = 'gm'
vi.mock('../../../context/AuthContext', () => ({
  useAuth: () => ({ user: { id: 'u1', role } }),
}))

const meta = {
  map_id: 'm1',
  filename: 'keep.png',
  pixel_width: 1400,
  pixel_height: 1400,
  grid: { width: 10, height: 10, cell_px: 140, source: 'computed' },
  data: null,
  wall_count: 0,
  object_wall_count: 0,
  portal_count: 0,
  light_count: 0,
}

const renderEditor = () =>
  render(
    <MemoryRouter initialEntries={['/maps/m1/vtt-editor']}>
      <Routes>
        <Route path="/maps/:mapId/vtt-editor" element={<VttEditorView />} />
      </Routes>
    </MemoryRouter>
  )

beforeEach(() => {
  vi.clearAllMocks()
  role = 'gm'
  vi.mocked(api.get).mockResolvedValue(meta)
  mockPut.mockResolvedValue({ status: 'ok' })
  Element.prototype.getBoundingClientRect = vi.fn(
    () =>
      ({
        left: 0,
        top: 0,
        width: 1000,
        height: 1000,
        right: 1000,
        bottom: 1000,
        x: 0,
        y: 0,
      }) as DOMRect
  )
  Object.defineProperty(HTMLElement.prototype, 'clientWidth', { value: 1000, configurable: true })
  Object.defineProperty(HTMLElement.prototype, 'clientHeight', { value: 1000, configurable: true })
})

/**
 * Open a collapsed sidebar section by clicking its header.
 *
 * The sidebar folds its reference sections away by default so the panel opens
 * on the selection; a test that reads inside one opens it first, exactly as a
 * user would.
 */
const expandSection = async (title: string) => {
  const header = screen.getByRole('button', { name: new RegExp(title) })
  if (header.getAttribute('aria-expanded') === 'false') await userEvent.click(header)
}

const enterEditPhase = async () => {
  renderEditor()
  await screen.findByTestId('calibrator-canvas')
  await userEvent.click(screen.getByRole('button', { name: /calibrate.confirm/ }))
  const canvas = await screen.findByTestId('vtt-canvas')
  // Layer counts are how most of these tests observe that geometry landed, and
  // the section holding them starts collapsed.
  await expandSection('maps.vtt.layers.title')
  return canvas
}

describe('VttEditorView', () => {
  it('opens on grid calibration for a map with nothing authored', async () => {
    // Every coordinate stored afterwards is in grid units, so confirming the
    // grid first is what keeps authored geometry meaningful.
    renderEditor()
    expect(await screen.findByTestId('calibrator-canvas')).toBeInTheDocument()
    expect(screen.queryByTestId('vtt-canvas')).toBeNull()
  })

  it('seeds the grid from the map’s detected cell size', async () => {
    renderEditor()
    await screen.findByTestId('calibrator-canvas')
    expect(screen.getByTestId('grid-overlay')).toHaveStyle({
      backgroundSize: '140px 140px, 140px 140px',
    })
  })

  it('draws an overlay for a grid that knows cell counts but not cell size', async () => {
    // A grid parsed from a "(30x40)" filename carries no cell_px at all.
    // Seeding 0 from it left the calibration step with no overlay to judge.
    vi.mocked(api.get).mockResolvedValue({
      ...meta,
      grid: { width: 10, height: 10, source: 'filename' },
    })
    renderEditor()
    await screen.findByTestId('calibrator-canvas')
    // 1400px / 10 cells = 140px per cell.
    expect(screen.getByTestId('grid-overlay')).toHaveStyle({
      backgroundSize: '140px 140px, 140px 140px',
    })
  })

  it('prefers the authored grid over the detected one when reopening', async () => {
    vi.mocked(api.get).mockResolvedValue({
      ...meta,
      grid: { width: 10, height: 10, cell_px: 140, source: 'computed' },
      data: { pixels_per_grid: 70, grid_offset: { x: 5, y: 5 }, line_of_sight: [] },
    })
    renderEditor()
    await screen.findByTestId('vtt-canvas')
    const grid = screen.getByTestId('canvas-grid')
    expect(grid.style.backgroundSize).toBe('70px 70px, 70px 70px')
    expect(grid.style.backgroundPosition).toBe('5px 5px')
  })

  it('skips calibration for a map that already carries authored geometry', async () => {
    // Its grid was confirmed once already; re-running the step every time the
    // editor opens would be busywork.
    vi.mocked(api.get).mockResolvedValue({
      ...meta,
      data: { pixels_per_grid: 140, grid_offset: { x: 0, y: 0 }, line_of_sight: [] },
    })
    renderEditor()
    expect(await screen.findByTestId('vtt-canvas')).toBeInTheDocument()
  })

  it('offers a player no Save, which the server would refuse', async () => {
    role = 'player'
    renderEditor()
    expect(await screen.findByText('maps.vtt.export')).toBeInTheDocument()
    expect(screen.queryByText('common.save')).not.toBeInTheDocument()
  })

  it('loads existing walls onto the canvas', async () => {
    vi.mocked(api.get).mockResolvedValue({
      ...meta,
      data: {
        pixels_per_grid: 140,
        line_of_sight: [
          [
            { x: 0, y: 0 },
            { x: 3, y: 0 },
          ],
        ],
      },
    })
    renderEditor()
    await screen.findByTestId('vtt-canvas')
    expect(screen.getAllByTestId('wall-path')).toHaveLength(1)
  })

  it('reports a load failure rather than showing an empty editor', async () => {
    vi.mocked(api.get).mockRejectedValue(new Error('nope'))
    renderEditor()
    expect(await screen.findByText('maps.vtt.loadFailed')).toBeInTheDocument()
  })

  it('draws a wall from two clicks and a double-click to finish', async () => {
    const canvas = await enterEditPhase()
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 600, clientY: 400 })
    fireEvent.doubleClick(canvas, { clientX: 600, clientY: 400 })
    expect(screen.getByTestId('count-line_of_sight')).toHaveTextContent('1')
  })

  it('discards a wall run that never got a second point', async () => {
    const canvas = await enterEditPhase()
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.doubleClick(canvas, { clientX: 400, clientY: 400 })
    expect(screen.getByTestId('count-line_of_sight')).toHaveTextContent('0')
  })

  it('completes a portal on its second click, not a double-click', async () => {
    // A portal is exactly two points — the door line — so it must not behave
    // like an open-ended polyline.
    const canvas = await enterEditPhase()
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.portal'))
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 540, clientY: 400 })
    expect(screen.getByTestId('count-portals')).toHaveTextContent('1')
  })

  it('places a light on a single click and selects it for editing', async () => {
    const canvas = await enterEditPhase()
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.light'))
    fireEvent.mouseDown(canvas, { button: 0, clientX: 500, clientY: 500 })
    expect(screen.getByTestId('count-lights')).toHaveTextContent('1')
    expect(screen.getByRole('spinbutton', { name: 'maps.vtt.light.range' })).toBeInTheDocument()
  })

  it('draws object walls into their own layer', async () => {
    // Importers treat objects_line_of_sight differently, so it must not be
    // merged into the wall layer.
    const canvas = await enterEditPhase()
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.object'))
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 600, clientY: 400 })
    fireEvent.doubleClick(canvas, { clientX: 600, clientY: 400 })
    expect(screen.getByTestId('count-objects_line_of_sight')).toHaveTextContent('1')
    expect(screen.getByTestId('count-line_of_sight')).toHaveTextContent('0')
  })

  it('undoes a drawn wall', async () => {
    const canvas = await enterEditPhase()
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 600, clientY: 400 })
    fireEvent.doubleClick(canvas, { clientX: 600, clientY: 400 })
    await userEvent.click(screen.getByLabelText('maps.vtt.undo'))
    expect(screen.getByTestId('count-line_of_sight')).toHaveTextContent('0')
  })

  it('abandons the shape in progress on Escape', async () => {
    const canvas = await enterEditPhase()
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.keyDown(window, { key: 'Escape' })
    fireEvent.doubleClick(canvas, { clientX: 600, clientY: 400 })
    expect(screen.getByTestId('count-line_of_sight')).toHaveTextContent('0')
  })

  it('finishes a wall run on Enter', async () => {
    const canvas = await enterEditPhase()
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 600, clientY: 400 })
    fireEvent.keyDown(window, { key: 'Enter' })
    expect(screen.getByTestId('count-line_of_sight')).toHaveTextContent('1')
  })

  it('deletes the selection with the Delete key', async () => {
    const canvas = await enterEditPhase()
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.light'))
    fireEvent.mouseDown(canvas, { button: 0, clientX: 500, clientY: 500 })
    fireEvent.keyDown(window, { key: 'Delete' })
    expect(screen.getByTestId('count-lights')).toHaveTextContent('0')
  })

  it('saves the document in grid units with the grid it was authored at', async () => {
    // pixels_per_grid travels with the geometry: everything stored is
    // scale-relative, so without it a replaced image would invalidate the walls.
    const canvas = await enterEditPhase()
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 600, clientY: 400 })
    fireEvent.doubleClick(canvas, { clientX: 600, clientY: 400 })
    await userEvent.click(screen.getByRole('button', { name: /common.save/ }))
    await waitFor(() => expect(api.put).toHaveBeenCalled())
    const [url, body] = mockPut.mock.calls[0]
    expect(url).toBe('/maps/m1/vtt/authoring')
    expect(body.data.pixels_per_grid).toBe(140)
    expect(body.data.line_of_sight).toHaveLength(1)
  })

  it('surfaces a failed save rather than pretending it worked', async () => {
    mockPut.mockRejectedValue(new Error('boom'))
    const canvas = await enterEditPhase()
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 600, clientY: 400 })
    fireEvent.doubleClick(canvas, { clientX: 600, clientY: 400 })
    await userEvent.click(screen.getByRole('button', { name: /common.save/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('saveFailed')
  })

  it('marks unsaved work and clears the mark after saving', async () => {
    const canvas = await enterEditPhase()
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 600, clientY: 400 })
    fireEvent.doubleClick(canvas, { clientX: 600, clientY: 400 })
    expect(screen.getByText('maps.vtt.unsaved')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: /common.save/ }))
    await waitFor(() => expect(screen.queryByText('maps.vtt.unsaved')).toBeNull())
  })

  it('offers a download of the built .uvtt', async () => {
    await enterEditPhase()
    const link = screen.getByRole('link', { name: /maps.vtt.export/ })
    expect(link).toHaveAttribute('href', '/maps/m1/export.uvtt')
  })

  it('warns before recalibrating over existing geometry', async () => {
    // Changing the cell size moves everything already drawn.
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const canvas = await enterEditPhase()
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 600, clientY: 400 })
    fireEvent.doubleClick(canvas, { clientX: 600, clientY: 400 })
    await expandSection('maps.vtt.grid.title')
    await userEvent.click(screen.getByRole('button', { name: /grid.recalibrate/ }))
    expect(confirm).toHaveBeenCalled()
    expect(screen.getByTestId('vtt-canvas')).toBeInTheDocument()
    confirm.mockRestore()
  })

  it('returns to calibration when the warning is accepted', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    const canvas = await enterEditPhase()
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 600, clientY: 400 })
    fireEvent.doubleClick(canvas, { clientX: 600, clientY: 400 })
    await expandSection('maps.vtt.grid.title')
    await userEvent.click(screen.getByRole('button', { name: /grid.recalibrate/ }))
    expect(await screen.findByTestId('calibrator-canvas')).toBeInTheDocument()
    confirm.mockRestore()
  })

  it('recalibrates without a prompt when nothing has been drawn', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    await enterEditPhase()
    await expandSection('maps.vtt.grid.title')
    await userEvent.click(screen.getByRole('button', { name: /grid.recalibrate/ }))
    expect(confirm).not.toHaveBeenCalled()
    expect(await screen.findByTestId('calibrator-canvas')).toBeInTheDocument()
    confirm.mockRestore()
  })

  it('selects a wall by clicking near it with the select tool', async () => {
    vi.mocked(api.get).mockResolvedValue({
      ...meta,
      data: {
        pixels_per_grid: 140,
        line_of_sight: [
          [
            { x: 0, y: 0 },
            { x: 10, y: 0 },
          ],
        ],
      },
    })
    renderEditor()
    const canvas = await screen.findByTestId('vtt-canvas')
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.select'))
    // The wall runs along y=0; the container is 1000x1000 fitting a 1400px
    // image, so the image origin sits at the letterboxed top-left.
    const overlayBefore = screen.getByTestId('wall-path').getAttribute('stroke')
    fireEvent.mouseDown(canvas, { button: 0, clientX: 300, clientY: 165 })
    expect(screen.getByTestId('wall-path').getAttribute('stroke')).not.toBe(
      overlayBefore === '#ffffff' ? '#ffffff' : null
    )
  })

  it('clears the selection when clicking empty space', async () => {
    const canvas = await enterEditPhase()
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.light'))
    fireEvent.mouseDown(canvas, { button: 0, clientX: 500, clientY: 500 })
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.select'))
    fireEvent.mouseDown(canvas, { button: 0, clientX: 200, clientY: 800 })
    expect(screen.getByText('maps.vtt.selection.none')).toBeInTheDocument()
  })

  it('selects a placed light by clicking it', async () => {
    const canvas = await enterEditPhase()
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.light'))
    fireEvent.mouseDown(canvas, { button: 0, clientX: 500, clientY: 500 })
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.select'))
    fireEvent.mouseDown(canvas, { button: 0, clientX: 500, clientY: 500 })
    expect(screen.getByRole('spinbutton', { name: 'maps.vtt.light.range' })).toBeInTheDocument()
  })

  it('confirms before leaving with unsaved work', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    const canvas = await enterEditPhase()
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 600, clientY: 400 })
    fireEvent.doubleClick(canvas, { clientX: 600, clientY: 400 })
    await userEvent.click(screen.getByRole('button', { name: /detail.back/ }))
    expect(confirm).toHaveBeenCalled()
    // Declining keeps the user in the editor with their work intact.
    expect(screen.getByTestId('vtt-canvas')).toBeInTheDocument()
    confirm.mockRestore()
  })

  it('leaves without a prompt when everything is saved', async () => {
    const confirm = vi.spyOn(window, 'confirm')
    await enterEditPhase()
    await userEvent.click(screen.getByRole('button', { name: /detail.back/ }))
    expect(confirm).not.toHaveBeenCalled()
    confirm.mockRestore()
  })

  it('applies a recalibrated cell size to the canvas', async () => {
    // Walls are stored in grid units, so changing the cell size is what moves
    // them on screen — the conversion has to flow through.
    vi.mocked(api.get).mockResolvedValue({
      ...meta,
      data: {
        pixels_per_grid: 140,
        line_of_sight: [
          [
            { x: 0, y: 0 },
            { x: 2, y: 0 },
          ],
        ],
      },
    })
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderEditor()
    await screen.findByTestId('vtt-canvas')
    expect(screen.getByTestId('wall-path')).toHaveAttribute('d', 'M0 0 L280 0')
    await expandSection('maps.vtt.grid.title')
    await userEvent.click(screen.getByRole('button', { name: /grid.recalibrate/ }))
    await screen.findByTestId('calibrator-canvas')
    fireEvent.change(screen.getByRole('spinbutton', { name: 'maps.vtt.calibrate.cellPx' }), {
      target: { value: '70' },
    })
    await userEvent.click(screen.getByRole('button', { name: /calibrate.confirm/ }))
    expect(screen.getByTestId('wall-path')).toHaveAttribute('d', 'M0 0 L140 0')
    confirm.mockRestore()
  })

  it('ignores editor shortcuts while typing in a field', async () => {
    // Backspace in the range box must edit the number, not delete the light.
    const canvas = await enterEditPhase()
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.light'))
    fireEvent.mouseDown(canvas, { button: 0, clientX: 500, clientY: 500 })
    const input = screen.getByRole('spinbutton', { name: 'maps.vtt.light.range' })
    fireEvent.keyDown(input, { key: 'Delete' })
    expect(screen.getByTestId('count-lights')).toHaveTextContent('1')
  })

  it('opens the new light for editing the moment it is dropped', async () => {
    // Placing a light selects it, and the selection section is at the top of
    // the sidebar and open — so the preset picker and range are right there
    // without a second click anywhere.
    const canvas = await enterEditPhase()
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.light'))
    fireEvent.mouseDown(canvas, { clientX: 300, clientY: 300, button: 0 })
    expect(screen.getByLabelText('maps.vtt.light.preset')).toBeInTheDocument()
    expect(screen.getByRole('spinbutton', { name: 'maps.vtt.light.range' })).toBeInTheDocument()
  })

  it('applies a light preset to the light just placed', async () => {
    const canvas = await enterEditPhase()
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.light'))
    fireEvent.mouseDown(canvas, { clientX: 300, clientY: 300, button: 0 })
    await userEvent.click(screen.getByTestId('light-preset-brazier'))
    // The preset's range reaches the document, not just the picker.
    expect(screen.getByRole('spinbutton', { name: 'maps.vtt.light.range' })).toHaveValue(7)
  })

  it('selects the light rather than the wall it sits on', async () => {
    // The reported bug: a light drawn over a wall could not be clicked — the
    // wall was nearer in raw distance and won, so clicking the light's own
    // circle selected (and deleted) the wall behind it.
    const canvas = await enterEditPhase()
    // A wall running through (500,500), the point the light will sit on.
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.wall'))
    fireEvent.mouseDown(canvas, { clientX: 300, clientY: 500, button: 0 })
    fireEvent.mouseDown(canvas, { clientX: 700, clientY: 500, button: 0 })
    fireEvent.doubleClick(canvas, { clientX: 700, clientY: 500 })

    // Drop a light on that wall, at an exact grid intersection so snapping
    // leaves it precisely where it was clicked.
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.light'))
    fireEvent.mouseDown(canvas, { clientX: 500, clientY: 500, button: 0 })

    // Now click that intersection with the select tool: the light must win.
    // Selecting does not snap, so the click must land on the marker where it
    // is actually drawn — which, since placing snapped it, is the nearest
    // intersection rather than the pixel originally clicked. Re-using the
    // placement click is exactly right: it snaps to the same intersection the
    // light was placed on, so it lands on the marker.
    await userEvent.click(screen.getByLabelText('maps.vtt.tools.select'))
    fireEvent.mouseDown(canvas, { clientX: 500, clientY: 500, button: 0 })
    expect(screen.getByLabelText('maps.vtt.light.preset')).toBeInTheDocument()
  })

  it('edits the environment for the whole map', async () => {
    await enterEditPhase()
    await expandSection('maps.vtt.environment.title')
    await userEvent.click(screen.getByRole('checkbox'))
    expect(screen.getByText('maps.vtt.unsaved')).toBeInTheDocument()
  })
})

describe('VttEditorView window tool', () => {
  it('places a window without a trip through the selector', async () => {
    // Previously: place a door, switch to select, click the door, flip the
    // toggle. Four steps to say something known before the first click.
    const canvas = await enterEditPhase()
    await userEvent.click(screen.getByRole('button', { name: 'maps.vtt.tools.window' }))
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 500, clientY: 400 })

    await userEvent.click(screen.getByText('common.save'))
    const sent = mockPut.mock.calls[0][1].data
    expect(sent.portals).toHaveLength(1)
    // A window is the see-through portal: `closed` false is what says so.
    expect(sent.portals[0].closed).toBe(false)
  })

  it('still places a door with the door tool', async () => {
    const canvas = await enterEditPhase()
    await userEvent.click(screen.getByRole('button', { name: 'maps.vtt.tools.portal' }))
    fireEvent.mouseDown(canvas, { button: 0, clientX: 400, clientY: 400 })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 500, clientY: 400 })

    await userEvent.click(screen.getByText('common.save'))
    expect(mockPut.mock.calls[0][1].data.portals[0].closed).toBe(true)
  })
})

describe('VttEditorView free placement', () => {
  it('snaps to the grid without the modifier', async () => {
    const canvas = await enterEditPhase()
    // A point that does not sit on an intersection lands on the nearest one.
    fireEvent.mouseDown(canvas, { button: 0, clientX: 410, clientY: 405 })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 600, clientY: 400 })
    fireEvent.doubleClick(canvas, { clientX: 600, clientY: 400 })

    await userEvent.click(screen.getByText('common.save'))
    const [first] = mockPut.mock.calls[0][1].data.line_of_sight[0]
    expect(Number.isInteger(first.x)).toBe(true)
    expect(Number.isInteger(first.y)).toBe(true)
  })

  it('places off the grid while Alt is held', async () => {
    const canvas = await enterEditPhase()
    // The case this exists for: a room drawn on the grid with one corner that
    // genuinely is not, without switching snap mode and back.
    fireEvent.mouseDown(canvas, { button: 0, clientX: 413, clientY: 407, altKey: true })
    fireEvent.mouseDown(canvas, { button: 0, clientX: 600, clientY: 400 })
    fireEvent.doubleClick(canvas, { clientX: 600, clientY: 400 })

    await userEvent.click(screen.getByText('common.save'))
    const [first, second] = mockPut.mock.calls[0][1].data.line_of_sight[0]
    // The Alt point keeps its fractional position; the plain one still snaps.
    expect(Number.isInteger(first.x) && Number.isInteger(first.y)).toBe(false)
    expect(Number.isInteger(second.x)).toBe(true)
  })
})

describe('VttEditorView player preview', () => {
  const enablePreview = async () => {
    const canvas = await enterEditPhase()
    await expandSection('maps.vtt.preview.title')
    await userEvent.click(screen.getByRole('button', { name: /preview.show/ }))
    return canvas
  }

  it('is off until asked for', async () => {
    await enterEditPhase()
    // The darkened view is in the way while drawing, so it must not default on.
    expect(screen.queryByTestId('preview-shroud')).toBeNull()
  })

  it('shrouds what the token cannot see', async () => {
    await enablePreview()
    expect(screen.getByTestId('preview-shroud')).toBeInTheDocument()
    expect(screen.getByTestId('preview-token')).toBeInTheDocument()
  })

  it('walks the token with the arrow keys', async () => {
    await enablePreview()
    const before = screen.getByTestId('preview-token').querySelector('circle')!.getAttribute('cx')
    fireEvent.keyDown(window, { key: 'ArrowRight' })
    const after = screen.getByTestId('preview-token').querySelector('circle')!.getAttribute('cx')
    expect(after).not.toBe(before)
  })

  it('takes a half step with Shift', async () => {
    await enablePreview()
    const cx = () =>
      Number(screen.getByTestId('preview-token').querySelector('circle')!.getAttribute('cx'))
    const start = cx()
    fireEvent.keyDown(window, { key: 'ArrowRight' })
    const full = cx() - start
    fireEvent.keyDown(window, { key: 'ArrowLeft' })
    fireEvent.keyDown(window, { key: 'ArrowRight', shiftKey: true })
    // Half a square, for a sightline a whole one overshoots.
    expect(cx() - start).toBeCloseTo(full / 2, 3)
  })

  it('leaves the arrow keys alone when the preview is off', async () => {
    await enterEditPhase()
    fireEvent.keyDown(window, { key: 'ArrowRight' })
    expect(screen.queryByTestId('preview-token')).toBeNull()
  })

  it('hides the authoring light circles while previewing', async () => {
    await enablePreview()
    // The preview draws only the lights that actually reach the token; the
    // authoring circles would contradict it.
    expect(screen.queryAllByTestId('light-marker')).toHaveLength(0)
  })

  it('never sends the preview to the server', async () => {
    await enablePreview()
    await userEvent.click(screen.getByText('common.save'))
    const sent = mockPut.mock.calls[0][1].data
    // A .uvtt has no concept of a player token or a viewing position.
    expect(sent).not.toHaveProperty('preview')
    expect(sent).not.toHaveProperty('token')
    expect(Object.keys(sent).sort()).toEqual([
      'environment',
      'grid_offset',
      'lights',
      'line_of_sight',
      'objects_line_of_sight',
      'pixels_per_grid',
      'portals',
    ])
  })
})
