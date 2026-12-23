import { describe, it, expect, vi, type Mock } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'
import useWikiPageList from './useWikiPageList'
import { campaigns } from '../../../api'

vi.mock('../../../api', () => ({ campaigns: { listWikiPages: vi.fn() } }))
const list = campaigns.listWikiPages as unknown as Mock

describe('useWikiPageList', () => {
  it('drops a refresh overtaken by a change of filter', async () => {
    list.mockResolvedValue([{ id: 'a' }])
    const { result } = renderHook(() => useWikiPageList('c1', false, vi.fn()))
    await waitFor(() => expect(result.current.pages).toEqual([{ id: 'a' }]))

    let answer!: (pages: unknown[]) => void
    list.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)))
    let refreshed!: Promise<void>
    act(() => {
      refreshed = result.current.refreshList()
    })
    list.mockResolvedValue([{ id: 'mine' }])
    act(() => result.current.setOnlyMine(true))
    await waitFor(() => expect(result.current.pages).toEqual([{ id: 'mine' }]))

    await act(async () => {
      answer([{ id: 'a' }, { id: 'b' }])
      await refreshed
    })
    expect(result.current.pages).toEqual([{ id: 'mine' }])
  })

  it('keeps a refresh over a slower load that began before it', async () => {
    list.mockResolvedValue([{ id: 'a' }])
    const { result } = renderHook(() => useWikiPageList('c1', false, vi.fn()))
    await waitFor(() => expect(result.current.pages).toEqual([{ id: 'a' }]))

    let answer!: (pages: unknown[]) => void
    list.mockReturnValueOnce(new Promise((resolve) => (answer = resolve)))
    act(() => result.current.loadList())
    list.mockResolvedValue([{ id: 'a' }, { id: 'b' }])
    await act(() => result.current.refreshList())
    await act(async () => answer([{ id: 'a' }]))
    expect(result.current.pages).toEqual([{ id: 'a' }, { id: 'b' }])
  })
})
