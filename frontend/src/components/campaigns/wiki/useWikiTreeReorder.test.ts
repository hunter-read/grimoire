import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import type { Mock } from 'vitest'
import type { DragEvent } from 'react'
import { act, renderHook, waitFor } from '@testing-library/react'

vi.mock('../../../api', () => ({
  campaigns: { updateWikiPage: vi.fn(), reorderWikiPages: vi.fn() },
}))

import { campaigns, type Schema } from '../../../api'
import useWikiTreeReorder from './useWikiTreeReorder'

type WikiPage = Schema<'WikiPageListItem'>

const updateWikiPage = campaigns.updateWikiPage as unknown as Mock
const reorderWikiPages = campaigns.reorderWikiPages as unknown as Mock

const mk = (id: string, parent_id: string | null, sort_order: number) =>
  ({ id, title: id.toUpperCase(), parent_id, sort_order }) as unknown as WikiPage

// a, b, c at the root; a1 under a.
const pages = [mk('a', null, 1), mk('b', null, 2), mk('c', null, 3), mk('a1', 'a', 1)]
const byId = (id: string) => pages.find((p) => p.id === id)!

const t = (key: string, opts?: Record<string, unknown>) =>
  opts ? `${key}:${JSON.stringify(opts)}` : key

// A drag event over a 30px-tall row, with the pointer at `y`.
function dragEvent(y = 15) {
  return {
    preventDefault: vi.fn(),
    stopPropagation: vi.fn(),
    clientY: y,
    dataTransfer: { effectAllowed: '' },
    currentTarget: { getBoundingClientRect: () => ({ top: 0, height: 30 }) },
  } as unknown as DragEvent<HTMLDivElement>
}

function setup(list: WikiPage[] | null = pages) {
  const loadList = vi.fn()
  const hook = renderHook(
    ({ p }: { p: WikiPage[] | null }) => useWikiTreeReorder('c1', p, loadList, t),
    { initialProps: { p: list } }
  )
  return { ...hook, loadList }
}

describe('useWikiTreeReorder', () => {
  let alertSpy: Mock
  beforeEach(() => {
    vi.clearAllMocks()
    updateWikiPage.mockResolvedValue({})
    reorderWikiPages.mockResolvedValue({})
    alertSpy = vi.fn()
    vi.stubGlobal('alert', alertSpy)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    document.body.innerHTML = ''
  })

  it('marks the drop zone under the pointer, but not over the dragged row itself', () => {
    const { result } = setup()
    act(() => result.current.onPageDragStart(dragEvent(), 'b'))
    act(() => result.current.onPageDragOver(dragEvent(2), byId('b')))
    expect(result.current.dropTarget).toBeNull()
    act(() => result.current.onPageDragOver(dragEvent(2), byId('c')))
    expect(result.current.dropTarget).toEqual({ id: 'c', where: 'before' })
    act(() => result.current.onPageDragOver(dragEvent(28), byId('c')))
    expect(result.current.dropTarget).toEqual({ id: 'c', where: 'after' })
    act(() => result.current.onPageDragOver(dragEvent(15), byId('c')))
    expect(result.current.dropTarget).toEqual({ id: 'c', where: 'inside' })
  })

  it('nests a page dropped on the middle of another', async () => {
    const { result, loadList } = setup()
    act(() => result.current.onPageDragStart(dragEvent(), 'b'))
    act(() => result.current.onPageDragOver(dragEvent(15), byId('c')))
    await act(() => result.current.onDropOnPage(dragEvent(15), byId('c')))
    expect(updateWikiPage).toHaveBeenCalledWith('c1', 'b', { parent_id: 'c' })
    expect(loadList).toHaveBeenCalled()
    expect(result.current.dropTarget).toBeNull()
  })

  it('reorders a page dropped after a sibling under another parent', async () => {
    const { result, loadList } = setup()
    act(() => result.current.onPageDragStart(dragEvent(), 'a1'))
    act(() => result.current.onPageDragOver(dragEvent(28), byId('b')))
    await act(() => result.current.onDropOnPage(dragEvent(28), byId('b')))
    expect(updateWikiPage).toHaveBeenCalledWith('c1', 'a1', { parent_id: '' })
    expect(reorderWikiPages).toHaveBeenCalledWith('c1', ['a', 'b', 'a1', 'c'])
    expect(loadList).toHaveBeenCalled()
  })

  it('refuses to drop a page into its own subtree', async () => {
    const { result } = setup()
    act(() => result.current.onPageDragStart(dragEvent(), 'a'))
    await act(() => result.current.onDropOnPage(dragEvent(15), byId('a1')))
    expect(updateWikiPage).not.toHaveBeenCalled()
  })

  it('reports a failed drop and reloads the tree', async () => {
    updateWikiPage.mockRejectedValue({ message: 'nope' })
    const { result, loadList } = setup()
    act(() => result.current.onPageDragStart(dragEvent(), 'b'))
    await act(() => result.current.onDropOnPage(dragEvent(15), byId('c')))
    expect(alertSpy).toHaveBeenCalledWith('nope')
    expect(loadList).toHaveBeenCalled()
  })

  it('ignores a drop with no drag in progress', async () => {
    const { result } = setup()
    await act(() => result.current.onDropOnPage(dragEvent(15), byId('c')))
    await act(() => result.current.onDropOnRoot())
    expect(updateWikiPage).not.toHaveBeenCalled()
    expect(reorderWikiPages).not.toHaveBeenCalled()
  })

  it('moves a page dropped on the empty space to the end of the root', async () => {
    const { result, loadList } = setup()
    act(() => result.current.onPageDragStart(dragEvent(), 'a1'))
    await act(() => result.current.onDropOnRoot())
    expect(updateWikiPage).toHaveBeenCalledWith('c1', 'a1', { parent_id: '' })
    expect(reorderWikiPages).toHaveBeenCalledWith('c1', ['a', 'b', 'c', 'a1'])
    expect(loadList).toHaveBeenCalled()
  })

  it('still reloads when a drop on the root fails', async () => {
    reorderWikiPages.mockRejectedValue({ message: 'down' })
    const { result, loadList } = setup()
    act(() => result.current.onPageDragStart(dragEvent(), 'b'))
    await act(() => result.current.onDropOnRoot())
    expect(alertSpy).toHaveBeenCalledWith('down')
    expect(loadList).toHaveBeenCalled()
  })

  it('swaps a page with its sibling from the keyboard and announces it', async () => {
    const { result } = setup()
    await act(() => result.current.moveWithKeyboard(byId('b'), -1))
    expect(reorderWikiPages).toHaveBeenCalledWith('c1', ['b', 'a', 'a1', 'c'])
    expect(result.current.treeStatus).toBe(
      'a11y.campaignNotes.movedTo:{"name":"B","position":1,"total":3}'
    )
  })

  it('does nothing past the end of the sibling list', async () => {
    const { result } = setup()
    await act(() => result.current.moveWithKeyboard(byId('c'), 1))
    expect(reorderWikiPages).not.toHaveBeenCalled()
  })

  it('reports a failed keyboard move', async () => {
    reorderWikiPages.mockRejectedValue({ message: 'down' })
    const { result, loadList } = setup()
    await act(() => result.current.moveWithKeyboard(byId('b'), 1))
    expect(alertSpy).toHaveBeenCalledWith('down')
    expect(loadList).toHaveBeenCalled()
    expect(result.current.treeStatus).toBe('')
  })

  it('puts focus back on the moved row once the list reloads', async () => {
    const link = document.createElement('a')
    link.href = '#'
    link.setAttribute('data-wiki-page-link', 'b')
    document.body.appendChild(link)
    const { result, rerender } = setup()
    await act(() => result.current.moveWithKeyboard(byId('b'), -1))
    rerender({ p: [...pages] })
    await waitFor(() => expect(document.activeElement).toBe(link))
  })
})
