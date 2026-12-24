import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import type { Mock } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import WikiMapView from './WikiMapView'

vi.mock('../../../api', () => ({
  mediaUrl: (path: string, params: Record<string, string> = {}) =>
    `/api${path}?${new URLSearchParams(params)}`,
  campaigns: {
    updateWikiFog: vi.fn(),
    paintWikiFog: vi.fn(),
    updateResource: vi.fn(),
  },
}))

import { campaigns, type Schema } from '../../../api'

const api = campaigns as unknown as Record<keyof typeof campaigns, Mock>
type Page = Schema<'WikiPageDetailOut'>
type Fog = Schema<'WikiMapFogOut'>

// Two cells across a map that is twice as wide as it is tall.
const fog = (over: Partial<Fog> = {}): Fog => ({
  enabled: true,
  shape: 'square',
  size: 0.5,
  offset_x: 0.25,
  offset_y: 0.25,
  revealed: [],
  ...over,
})

const mapPage = (over: Partial<Page> = {}): Page =>
  ({
    id: 'map1',
    title: 'Sword Coast',
    page_type: 'map',
    visibility: 'group',
    can_edit: true,
    map: { source: 'library', id: 'm1', name: 'coast.png', has_thumbnail: false },
    pins: [],
    fog: fog(),
    ...over,
  }) as Page

const GRID = { shape: 'square', size: 0.5, offset_x: 0.25, offset_y: 0.25 }
const WHOLE_MAP = [
  [0, 0],
  [1, 0],
]

const onPageChanged = vi.fn()

function view(page: Page, props: { isGm?: boolean; isGroup?: boolean } = {}) {
  return (
    <MemoryRouter>
      <WikiMapView
        campaignId="c1"
        page={page}
        pages={[]}
        isGm={props.isGm ?? true}
        isGroup={props.isGroup ?? true}
        noteHref={(id) => `#${id}`}
        onPageChanged={onPageChanged}
        onPagesChanged={() => {}}
      />
    </MemoryRouter>
  )
}

function mount(page = mapPage(), props: { isGm?: boolean; isGroup?: boolean } = {}) {
  const result = render(view(page, props))
  const img = screen.getByRole<HTMLImageElement>('img')
  Object.defineProperty(img, 'naturalWidth', { value: 400 })
  Object.defineProperty(img, 'naturalHeight', { value: 200 })
  fireEvent.load(img)
  return { ...result, img }
}

const open = () => fireEvent.click(screen.getByRole('button', { name: 'Fog' }))
const layer = () => screen.getByRole('application', { name: 'Map fog' })
const drag = (from: number, to: number) => {
  fireEvent.pointerDown(layer(), { button: 0, pointerId: 1, clientX: from, clientY: 100 })
  fireEvent.pointerMove(layer(), { pointerId: 1, clientX: to, clientY: 100 })
  fireEvent.pointerUp(layer(), { pointerId: 1 })
}

beforeEach(() => {
  vi.clearAllMocks()
  api.paintWikiFog.mockResolvedValue(fog())
  api.updateWikiFog.mockResolvedValue(fog())
  vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({
    left: 0,
    top: 0,
    width: 400,
    height: 200,
  } as DOMRect)
})
afterEach(() => vi.restoreAllMocks())

describe('fog on a map page', () => {
  it('is only for the GMs of a group campaign', () => {
    const { unmount } = mount(mapPage(), { isGroup: false })
    expect(screen.queryByRole('button', { name: 'Fog' })).toBeNull()
    unmount()
    mount(mapPage({ fog: null }), { isGm: false })
    expect(screen.queryByRole('button', { name: 'Fog' })).toBeNull()
    expect(screen.queryByTestId('fog-layer')).toBeNull()
  })

  it('shows players the picture made for them, and not a map to replace', () => {
    const page = mapPage({
      fog: null,
      map: { source: 'fogged', id: null, name: null, version: 'v1', has_thumbnail: false },
    })
    const { img, rerender } = mount(page, { isGm: false })
    expect(img.getAttribute('src')).toBe('/api/campaigns/c1/wiki/map1/map?v=v1')
    expect(screen.getByText('Parts of this map are still unexplored.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Replace map' })).toBeNull()

    // A reveal swaps the picture where it is, without going back to a spinner.
    rerender(view({ ...page, map: { ...page.map!, version: 'v2' } }, { isGm: false }))
    expect(screen.getByRole('img')).toBe(img)
    expect(img.getAttribute('src')).toContain('v=v2')
    expect(img.style.opacity).toBe('1')
  })

  it('turns on from the panel', async () => {
    mount(mapPage({ fog: null }))
    open()
    expect(screen.queryByRole('button', { name: 'Reveal' })).toBeNull()
    fireEvent.click(screen.getByRole('checkbox'))
    expect(await screen.findByRole('button', { name: 'Reveal', pressed: true })).toBeInTheDocument()
    expect(api.updateWikiFog).toHaveBeenCalledWith('c1', 'map1', { enabled: true })
    expect(layer()).toBeInTheDocument()
  })

  it('reveals what a drag passes over, and saves it once', async () => {
    api.paintWikiFog.mockResolvedValue(
      fog({
        revealed: [
          [0, 0],
          [1, 0],
        ],
      })
    )
    mount()
    open()
    drag(20, 380)
    await waitFor(() => expect(api.paintWikiFog).toHaveBeenCalledTimes(1))
    expect(api.paintWikiFog).toHaveBeenCalledWith('c1', 'map1', {
      reveal: [
        [0, 0],
        [1, 0],
      ],
      hide: [],
      grid: GRID,
    })
    // Painting it again changes nothing, so nothing is sent.
    drag(20, 380)
    fireEvent.click(screen.getByRole('button', { name: 'Hide' }))
    drag(300, 320)
    await waitFor(() => expect(api.paintWikiFog).toHaveBeenCalledTimes(2))
    expect(api.paintWikiFog).toHaveBeenLastCalledWith('c1', 'map1', {
      reveal: [],
      hide: [[1, 0]],
      grid: GRID,
    })
  })

  it('works from the keyboard', async () => {
    mount()
    open()
    fireEvent.focus(layer())
    fireEvent.keyDown(layer(), { key: 'ArrowLeft' })
    fireEvent.keyDown(layer(), { key: 'ArrowLeft' }) // off the map: stays
    expect(screen.getByText('Column 1, row 1: hidden')).toBeInTheDocument()
    fireEvent.keyDown(layer(), { key: ' ' })
    expect(screen.getByText('Column 1, row 1: revealed')).toBeInTheDocument()
    await waitFor(() =>
      expect(api.paintWikiFog).toHaveBeenCalledWith('c1', 'map1', {
        reveal: [[0, 0]],
        hide: [],
        grid: GRID,
      })
    )
  })

  it('puts back what could not be saved', async () => {
    api.paintWikiFog.mockRejectedValue(new Error('No connection'))
    mount()
    open()
    drag(20, 30)
    expect(await screen.findByRole('alert')).toHaveTextContent('No connection')
    fireEvent.focus(layer())
    fireEvent.pointerMove(layer(), { pointerId: 1, clientX: 20, clientY: 100 })
    expect(screen.getByText('Column 1, row 1: hidden')).toBeInTheDocument()
  })

  it('keeps later strokes when an earlier save answers', async () => {
    let answer!: (value: Fog) => void
    api.paintWikiFog.mockReturnValueOnce(new Promise<Fog>((resolve) => (answer = resolve)))
    api.paintWikiFog.mockReturnValue(new Promise(() => {}))
    mount()
    open()
    drag(20, 30)
    drag(300, 310)
    await waitFor(() => expect(api.paintWikiFog).toHaveBeenCalledTimes(1))
    answer(fog({ revealed: [[0, 0]] }))
    await waitFor(() => expect(api.paintWikiFog).toHaveBeenCalledTimes(2))
    fireEvent.focus(layer())
    fireEvent.pointerMove(layer(), { pointerId: 1, clientX: 300, clientY: 100 })
    expect(screen.getByText('Column 2, row 1: revealed')).toBeInTheDocument()
  })

  it('leaves the map to be moved with the move tool', () => {
    mount()
    open()
    fireEvent.click(screen.getByRole('button', { name: 'Move the map' }))
    expect(screen.queryByRole('application')).toBeNull()
    expect(screen.getByTestId('fog-layer').style.pointerEvents).toBe('none')
  })

  it('reveals or hides everything at once', async () => {
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
    mount()
    open()
    expect(screen.getByRole('button', { name: 'Hide everything' })).toBeDisabled()
    api.paintWikiFog.mockResolvedValue(fog({ revealed: [[0, 0]] }))
    fireEvent.click(screen.getByRole('button', { name: 'Reveal everything' }))
    await waitFor(() => expect(api.paintWikiFog).toHaveBeenCalledTimes(1))
    expect(api.paintWikiFog.mock.calls[0][2]).toMatchObject({ reveal: WHOLE_MAP, hide: [] })
    fireEvent.click(screen.getByRole('button', { name: 'Hide everything' }))
    confirm.mockReturnValue(true)
    fireEvent.click(screen.getByRole('button', { name: 'Hide everything' }))
    await waitFor(() => expect(api.paintWikiFog).toHaveBeenCalledTimes(2))
    expect(confirm).toHaveBeenCalledTimes(2)
  })

  it('waits for the picture before it can be revealed whole', () => {
    render(view(mapPage()))
    open()
    expect(screen.getByRole('button', { name: 'Reveal everything' })).toBeDisabled()
  })

  it('takes a second finger for a zoom, and shows nobody what it passed over', async () => {
    mount()
    open()
    fireEvent.pointerDown(layer(), { button: 0, pointerId: 1, clientX: 20, clientY: 100 })
    fireEvent.pointerDown(layer(), { button: 0, pointerId: 2, clientX: 380, clientY: 100 })
    fireEvent.pointerMove(layer(), { pointerId: 1, clientX: 200, clientY: 100 })
    fireEvent.pointerMove(layer(), { pointerId: 2, clientX: 300, clientY: 100 })
    fireEvent.pointerUp(layer(), { pointerId: 2 })
    fireEvent.pointerUp(layer(), { pointerId: 1 })
    expect(screen.getByRole('button', { name: 'Hide everything' })).toBeDisabled()
    // And the next stroke is one again.
    drag(20, 30)
    await waitFor(() => expect(api.paintWikiFog).toHaveBeenCalledTimes(1))
    expect(api.paintWikiFog.mock.calls[0][2]).toMatchObject({ reveal: [[0, 0]], hide: [] })
  })

  it('shows what came in during a stroke that is dropped, and paints again after', async () => {
    const { rerender } = mount()
    open()
    const touch = (pointerId: number, clientX: number) =>
      fireEvent.pointerDown(layer(), { button: 0, pointerId, clientX, clientY: 100 })
    touch(1, 20)
    rerender(view(mapPage({ fog: fog({ revealed: [[1, 0]] }) })))
    touch(2, 380)
    fireEvent.focus(layer())
    fireEvent.keyDown(layer(), { key: 'ArrowRight' })
    expect(screen.getByText('Column 2, row 1: revealed')).toBeInTheDocument()
    fireEvent.keyDown(layer(), { key: 'ArrowLeft' })
    expect(screen.getByText('Column 1, row 1: hidden')).toBeInTheDocument()
    // Closed before either finger is lifted, it still paints when opened again.
    fireEvent.click(screen.getByRole('button', { name: 'Done' }))
    open()
    touch(3, 20)
    fireEvent.pointerUp(layer(), { pointerId: 3 })
    await waitFor(() => expect(api.paintWikiFog).toHaveBeenCalledTimes(1))
  })

  it('reaches the cells along the edge from the keyboard', () => {
    // The first column's middle is left of the picture.
    mount(mapPage({ fog: fog({ offset_x: 0.45 }) }))
    open()
    fireEvent.focus(layer())
    fireEvent.keyDown(layer(), { key: 'ArrowLeft' })
    expect(screen.getByText('Column 1, row 1: hidden')).toBeInTheDocument()
  })

  it('saves a stroke that is cut short', async () => {
    mount()
    open()
    fireEvent.pointerDown(layer(), { button: 0, pointerId: 1, clientX: 20, clientY: 100 })
    fireEvent.click(screen.getByRole('button', { name: 'Done' }))
    await waitFor(() => expect(api.paintWikiFog).toHaveBeenCalledTimes(1))
    expect(api.paintWikiFog.mock.calls[0][2]).toMatchObject({ reveal: [[0, 0]] })
  })

  it('shows what another GM reveals', () => {
    const { rerender } = mount()
    open()
    rerender(view(mapPage({ fog: fog({ revealed: [[1, 0]] }) })))
    fireEvent.focus(layer())
    fireEvent.pointerMove(layer(), { pointerId: 1, clientX: 300, clientY: 100 })
    expect(screen.getByText('Column 2, row 1: revealed')).toBeInTheDocument()
  })

  it('counts cells from the edge of the picture', () => {
    mount(mapPage({ fog: fog({ offset_x: 0.75 }) }))
    open()
    fireEvent.focus(layer())
    fireEvent.pointerMove(layer(), { pointerId: 1, clientX: 20, clientY: 100 })
    expect(screen.getByText('Column 1, row 1: hidden')).toBeInTheDocument()
  })

  it('stays dimmed for a GM who can no longer change the campaign', () => {
    mount(mapPage({ can_edit: false }), { isGm: false })
    expect(screen.getByTestId('fog-layer')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Fog' })).toBeNull()
  })

  it('tries a grid out before using it', async () => {
    mount(mapPage({ fog: fog({ revealed: [[0, 0]] }) }))
    open()
    fireEvent.click(screen.getByRole('button', { name: 'Change grid' }))
    expect(screen.getByText('A new grid hides everything you have revealed.')).toBeInTheDocument()
    expect(screen.getByLabelText('Cells')).toHaveFocus()
    fireEvent.change(screen.getByLabelText('Cells'), { target: { value: 'hex_flat' } })
    fireEvent.change(screen.getByLabelText(/cells across/), { target: { value: '10' } })
    fireEvent.change(screen.getByLabelText('Shift sideways'), { target: { value: '50' } })
    expect(screen.getByLabelText('10 cells across')).toBeInTheDocument()
    expect(api.updateWikiFog).not.toHaveBeenCalled()

    api.updateWikiFog.mockResolvedValue(fog({ shape: 'hex_flat', size: 0.1 }))
    fireEvent.click(screen.getByRole('button', { name: 'Use this grid' }))
    // The focus moves in an effect, which can run just after the button appears.
    await waitFor(() => expect(screen.getByRole('button', { name: 'Change grid' })).toHaveFocus())
    expect(api.updateWikiFog).toHaveBeenCalledWith('c1', 'map1', {
      shape: 'hex_flat',
      size: 0.1,
      offset_x: 0.05,
      offset_y: 0.25,
    })
  })

  it('lets go of a grid that is cancelled', () => {
    mount()
    open()
    fireEvent.click(screen.getByRole('button', { name: 'Change grid' }))
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.getByRole('button', { name: 'Change grid' })).toBeInTheDocument()
    expect(api.updateWikiFog).not.toHaveBeenCalled()
  })

  it('warns that the whole map is open elsewhere, and closes it', async () => {
    mount(mapPage({ fog: fog({ open_resource_id: 'r1' }) }))
    open()
    api.updateResource.mockRejectedValueOnce(new Error('Not now'))
    fireEvent.click(screen.getByRole('button', { name: 'Make it GM only' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Not now')
    api.updateResource.mockResolvedValue({})
    fireEvent.click(screen.getByRole('button', { name: 'Make it GM only' }))
    await waitFor(() => expect(screen.queryByRole('note')).toBeNull())
    expect(api.updateResource).toHaveBeenCalledWith('c1', 'r1', { visibility: 'gm' })
  })

  it('reads the page afresh when it is done', () => {
    mount()
    open()
    fireEvent.click(screen.getByRole('button', { name: 'Done' }))
    expect(onPageChanged).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('application')).toBeNull()
    // Still dimmed for the GM, so they can tell what players don't see.
    expect(screen.getByTestId('fog-layer')).toBeInTheDocument()
  })

  it('gives way to the pins', () => {
    mount()
    open()
    fireEvent.click(screen.getByRole('button', { name: 'Edit pins' }))
    expect(screen.queryByRole('application')).toBeNull()
    open()
    expect(screen.getByRole('button', { name: 'Edit pins' })).toHaveAttribute(
      'aria-pressed',
      'false'
    )
  })
})
