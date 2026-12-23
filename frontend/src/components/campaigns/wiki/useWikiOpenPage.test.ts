import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import type { Mock } from 'vitest'
import { createElement, type ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { act, renderHook, waitFor } from '@testing-library/react'

vi.mock('../../../api', () => ({
  campaigns: { getWikiPage: vi.fn() },
}))

import { campaigns } from '../../../api'
import { headingDomId } from '../wikiHeadings'
import useWikiOpenPage from './useWikiOpenPage'

const getWikiPage = campaigns.getWikiPage as unknown as Mock

const page = { id: 'p1', title: 'Dragons', body: '# Lair' }

function setup(selectedId: string | null = 'p1', state?: { editNote: string }) {
  const setSelectedId = vi.fn()
  const loadList = vi.fn()
  const hook = renderHook(
    ({ id }: { id: string | null }) => useWikiOpenPage('c1', id, setSelectedId, loadList),
    {
      initialProps: { id: selectedId },
      wrapper: ({ children }: { children: ReactNode }) =>
        createElement(MemoryRouter, { initialEntries: [{ pathname: '/', state }] }, children),
    }
  )
  return { ...hook, setSelectedId, loadList }
}

describe('useWikiOpenPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    getWikiPage.mockResolvedValue(page)
  })
  afterEach(() => {
    document.body.innerHTML = ''
  })

  it('fetches the selected page and clears it when nothing is selected', async () => {
    const { result, rerender } = setup()
    await waitFor(() => expect(result.current.page).toEqual(page))
    expect(getWikiPage).toHaveBeenCalledWith('c1', 'p1')
    rerender({ id: null })
    await waitFor(() => expect(result.current.page).toBeNull())
  })

  it('opens a page made elsewhere in the editor, the once', async () => {
    getWikiPage.mockImplementation((_id: string, id: string) =>
      Promise.resolve({ ...page, id, can_edit: true })
    )
    const { result, rerender } = setup('p1', { editNote: 'p1' })
    await waitFor(() => expect(result.current.editing).toBe(true))
    rerender({ id: 'p2' })
    await waitFor(() => expect(result.current.page?.id).toBe('p2'))
    rerender({ id: 'p1' })
    await waitFor(() => expect(result.current.page?.id).toBe('p1'))
    expect(result.current.editing).toBe(false)
  })

  it('does not open one the viewer can only read in the editor', async () => {
    const { result } = setup('p1', { editNote: 'p1' })
    await waitFor(() => expect(result.current.page).toEqual(page))
    expect(result.current.editing).toBe(false)
  })

  it('shows no page when the fetch fails', async () => {
    getWikiPage.mockRejectedValue(new Error('gone'))
    const { result } = setup()
    await waitFor(() => expect(getWikiPage).toHaveBeenCalled())
    await act(async () => {})
    expect(result.current.page).toBeNull()
  })

  it('drops a response for a selection that has since moved on', async () => {
    let resolveFirst: (v: unknown) => void = () => {}
    getWikiPage.mockReturnValueOnce(new Promise((r) => (resolveFirst = r)))
    getWikiPage.mockResolvedValueOnce({ ...page, id: 'p2', title: 'Wyrms' })
    const { result, rerender } = setup()
    rerender({ id: 'p2' })
    await waitFor(() => expect(result.current.page?.id).toBe('p2'))
    await act(async () => resolveFirst(page))
    expect(result.current.page?.id).toBe('p2')
  })

  it('reloads the list when a link points at no visible page', () => {
    const { result, loadList, setSelectedId } = setup(null)
    act(() => result.current.openPage(null))
    expect(loadList).toHaveBeenCalled()
    expect(setSelectedId).not.toHaveBeenCalled()
  })

  it('opens the target page and scrolls to the heading once it is on screen', async () => {
    const heading = document.createElement('h2')
    heading.id = headingDomId('Lair')
    const scrollIntoView = vi.fn()
    heading.scrollIntoView = scrollIntoView
    document.body.appendChild(heading)
    const { result, setSelectedId } = setup()
    await waitFor(() => expect(result.current.page).toEqual(page))
    act(() => result.current.openPage({ id: 'p1' }, 'Lair'))
    expect(setSelectedId).toHaveBeenCalledWith('p1')
    await waitFor(() => expect(scrollIntoView).toHaveBeenCalled())
  })
})
