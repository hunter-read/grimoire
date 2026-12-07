import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import type { Mock } from 'vitest'
import { act, renderHook } from '@testing-library/react'

vi.mock('../../../api', () => ({
  campaigns: {
    deleteWikiPage: vi.fn(),
    hideWikiPage: vi.fn(),
    unhideWikiPage: vi.fn(),
    updateWikiPage: vi.fn(),
  },
}))

import { campaigns, type Schema } from '../../../api'
import useWikiPageActions from './useWikiPageActions'

type WikiPageDetail = Schema<'WikiPageDetailOut'>

const api = campaigns as unknown as Record<string, Mock>

const page = {
  id: 'p1',
  title: 'Dragons',
  visibility: 'members',
  shared_user_ids: ['u2'],
  shared_write_user_ids: ['u2'],
  is_hidden: false,
} as unknown as WikiPageDetail

const t = (key: string) => key

function setup({ open = page as WikiPageDetail | null, showHidden = false } = {}) {
  const setPage = vi.fn()
  const setSelectedId = vi.fn()
  const loadList = vi.fn()
  const { result } = renderHook(() =>
    useWikiPageActions({
      campaignId: 'c1',
      page: open,
      setPage,
      selectedId: open?.id ?? null,
      setSelectedId,
      showHidden,
      loadList,
      t,
    })
  )
  return { result, setPage, setSelectedId, loadList }
}

// Applies the last functional update passed to a setPage mock to `from`.
const applied = (setPage: Mock, from: WikiPageDetail | null = page) =>
  (setPage.mock.calls.at(-1)![0] as (p: WikiPageDetail | null) => WikiPageDetail | null)(from)

describe('useWikiPageActions', () => {
  let alertSpy: Mock
  beforeEach(() => {
    vi.clearAllMocks()
    for (const fn of Object.values(api)) fn.mockResolvedValue({})
    alertSpy = vi.fn()
    vi.stubGlobal('alert', alertSpy)
    vi.stubGlobal(
      'confirm',
      vi.fn(() => true)
    )
  })
  afterEach(() => vi.unstubAllGlobals())

  it('deletes the open page once confirmed and closes it', async () => {
    const { result, setPage, setSelectedId, loadList } = setup()
    await act(() => result.current.handleDelete())
    expect(api.deleteWikiPage).toHaveBeenCalledWith('c1', 'p1')
    expect(setSelectedId).toHaveBeenCalledWith(null)
    expect(setPage).toHaveBeenCalledWith(null)
    expect(loadList).toHaveBeenCalled()
  })

  it('keeps the page open when the delete fails', async () => {
    api.deleteWikiPage.mockRejectedValue({ message: 'locked' })
    const { result, setSelectedId } = setup()
    await act(() => result.current.handleDelete())
    expect(alertSpy).toHaveBeenCalledWith('locked')
    expect(setSelectedId).not.toHaveBeenCalled()
  })

  it('does not delete when the confirm is declined', async () => {
    vi.stubGlobal(
      'confirm',
      vi.fn(() => false)
    )
    const { result } = setup()
    await act(() => result.current.handleDelete())
    expect(api.deleteWikiPage).not.toHaveBeenCalled()
  })

  it('hides the open page and lets it go from the selection', async () => {
    const { result, setSelectedId, setPage, loadList } = setup()
    await act(() => result.current.toggleHidden(page))
    expect(api.hideWikiPage).toHaveBeenCalledWith('c1', 'p1')
    expect(setSelectedId).toHaveBeenCalledWith(null)
    expect(setPage).toHaveBeenCalledWith(null)
    expect(loadList).toHaveBeenCalledWith(undefined)
  })

  it('unhides a page and keeps the selection', async () => {
    const { result, setSelectedId, loadList } = setup()
    await act(() => result.current.toggleHidden({ id: 'p1', is_hidden: true }))
    expect(api.unhideWikiPage).toHaveBeenCalledWith('c1', 'p1')
    expect(setSelectedId).not.toHaveBeenCalled()
    expect(loadList).toHaveBeenCalledWith('p1')
  })

  it('reports a failed hide', async () => {
    api.hideWikiPage.mockRejectedValue({ message: 'no' })
    const { result, loadList } = setup()
    await act(() => result.current.toggleHidden(page))
    expect(alertSpy).toHaveBeenCalledWith('no')
    expect(loadList).not.toHaveBeenCalled()
  })

  it('patches the icon and tint, updating the open page', async () => {
    const { result, setPage, loadList } = setup()
    await act(async () => result.current.changeIcon('p1', 'dragon'))
    expect(api.updateWikiPage).toHaveBeenCalledWith('c1', 'p1', { icon: 'dragon' })
    expect(loadList).toHaveBeenCalledWith('p1')
    expect(applied(setPage)).toMatchObject({ icon: 'dragon' })
    await act(async () => result.current.changeIconColor('p1', null))
    expect(api.updateWikiPage).toHaveBeenCalledWith('c1', 'p1', { icon_color: '' })
    expect(applied(setPage, null)).toBeNull()
  })

  it('reports a failed icon change', async () => {
    api.updateWikiPage.mockRejectedValue({ message: 'bad' })
    const { result, loadList } = setup()
    await act(async () => result.current.changeIcon('p1', null))
    expect(alertSpy).toHaveBeenCalledWith('bad')
    expect(loadList).not.toHaveBeenCalled()
  })

  it('clears the share lists when the visibility leaves "members"', async () => {
    const { result, setPage } = setup()
    await act(async () => result.current.changeVisibility('gm'))
    expect(api.updateWikiPage).toHaveBeenCalledWith('c1', 'p1', {
      visibility: 'gm',
      shared_user_ids: [],
      shared_write_user_ids: [],
    })
    expect(applied(setPage)).toMatchObject({ visibility: 'gm', shared_user_ids: [] })
    expect(applied(setPage, null)).toBeNull()
  })

  it('keeps the share lists for "members"', async () => {
    const { result, setPage } = setup()
    await act(() => result.current.changePageVisibility('p1', 'members'))
    expect(applied(setPage)).toMatchObject({ shared_user_ids: ['u2'] })
  })

  it('reports a failed visibility change, and ignores it with no page open', async () => {
    api.updateWikiPage.mockRejectedValue({ message: 'bad' })
    const { result } = setup()
    await act(() => result.current.changePageVisibility('p2', 'group'))
    expect(alertSpy).toHaveBeenCalledWith('bad')
    const closed = setup({ open: null })
    closed.result.current.changeVisibility('group')
    await act(() => closed.result.current.changeShares([], []))
    expect(api.updateWikiPage).toHaveBeenCalledTimes(1)
  })

  it('saves who the open page is shared with', async () => {
    const { result, setPage } = setup()
    await act(() => result.current.changeShares(['u3'], []))
    expect(api.updateWikiPage).toHaveBeenCalledWith('c1', 'p1', {
      shared_user_ids: ['u3'],
      shared_write_user_ids: [],
    })
    expect(applied(setPage)).toMatchObject({ shared_user_ids: ['u3'] })
    expect(applied(setPage, null)).toBeNull()
  })

  it('reports a failed share change', async () => {
    api.updateWikiPage.mockRejectedValue({ message: 'bad' })
    const { result, setPage } = setup()
    await act(() => result.current.changeShares(['u3'], []))
    expect(alertSpy).toHaveBeenCalledWith('bad')
    expect(setPage).not.toHaveBeenCalled()
  })
})
