import { describe, it, expect, vi, beforeEach, afterEach, type Mock } from 'vitest'
import { act, renderHook, waitFor } from '@testing-library/react'
import useGmScreen from './useGmScreen'
import type { Panel } from './types'
import { CLIENT_ID } from '../../api/clientId'
import { installLive, sayHello, tell, uninstallLive } from '../../test/fakeLive'

vi.mock('../../api', () => ({
  gmScreen: {
    get: vi.fn(),
    party: vi.fn(),
    updatePanel: vi.fn(),
    saveLayout: vi.fn(),
    addPanel: vi.fn(),
    removePanel: vi.fn(),
    reset: vi.fn(),
  },
  characters: { update: vi.fn() },
}))

import { characters, gmScreen } from '../../api'
const api = gmScreen as unknown as Record<keyof typeof gmScreen, Mock>
const charactersApi = characters as unknown as { update: Mock }

const panel = (id: string, extra: Partial<Panel> = {}): Panel => ({
  id,
  kind: 'counter',
  title: '',
  x: 0,
  y: 0,
  w: 3,
  h: 3,
  config: {},
  state: { value: 0 },
  ...extra,
})

const party = {
  characters: [
    {
      id: 'c1',
      name: 'Rook',
      user_id: 'u1',
      owner_name: 'Ana',
      status: 'active',
      editable: true,
      schema_ref: 's',
      schema_name: 'S',
      values: { hp: 1 },
    },
  ],
  fields: [],
}

async function loaded() {
  const hook = renderHook(() => useGmScreen('camp'))
  await waitFor(() => expect(hook.result.current.panels).not.toBeNull())
  return hook
}

beforeEach(() => {
  vi.clearAllMocks()
  api.get.mockResolvedValue({ panels: [panel('a'), panel('b', { x: 3 })] })
  api.party.mockResolvedValue(party)
})

describe('useGmScreen', () => {
  it('loads the board and the party', async () => {
    const { result } = await loaded()
    expect(result.current.panels!.map((p) => p.id)).toEqual(['a', 'b'])
    await waitFor(() => expect(result.current.party.characters).toHaveLength(1))
    expect(api.get).toHaveBeenCalledWith('camp')
  })

  it('shows a change at once and keeps only the latest answer', async () => {
    const { result } = await loaded()
    let first!: (value: Panel) => void
    api.updatePanel
      .mockImplementationOnce(() => new Promise((resolve) => (first = resolve)))
      .mockResolvedValueOnce(panel('a', { state: { value: 2 } }))
    act(() => {
      void result.current.savePanel('a', { state: { value: 1 } })
    })
    expect(result.current.panels![0].state).toEqual({ value: 1 })
    await act(() => result.current.savePanel('a', { state: { value: 2 } }))
    // The first save answers late; its stale value is not applied.
    await act(async () => first(panel('a', { state: { value: 1 } })))
    expect(result.current.panels![0].state).toEqual({ value: 2 })
  })

  it('sends only the cells a move changed', async () => {
    const { result } = await loaded()
    await act(() =>
      result.current.moveCells([
        { id: 'a', x: 0, y: 3, w: 3, h: 3 },
        { id: 'b', x: 3, y: 0, w: 3, h: 3 },
      ])
    )
    expect(api.saveLayout).toHaveBeenCalledWith('camp', [{ id: 'a', x: 0, y: 3, w: 3, h: 3 }])
    expect(result.current.panels![0].y).toBe(3)
    api.saveLayout.mockClear()
    await act(() => result.current.moveCells([{ id: 'a', x: 0, y: 3, w: 3, h: 3 }]))
    expect(api.saveLayout).not.toHaveBeenCalled()
  })

  it('adds, removes and resets panels', async () => {
    const { result } = await loaded()
    api.addPanel.mockResolvedValue(panel('c', { kind: 'scratch' }))
    await act(() => result.current.addPanel('scratch', 'Scratch note'))
    expect(api.addPanel).toHaveBeenCalledWith('camp', { kind: 'scratch', title: 'Scratch note' })
    expect(result.current.panels!.map((p) => p.id)).toEqual(['a', 'b', 'c'])

    api.removePanel.mockResolvedValue({ panels: [panel('a')] })
    await act(() => result.current.removePanel('b'))
    expect(result.current.panels!.map((p) => p.id)).toEqual(['a'])

    api.reset.mockResolvedValue({ panels: [panel('a', { state: { value: 9 } })] })
    await act(() => result.current.reset('scene'))
    expect(api.reset).toHaveBeenCalledWith('camp', 'scene')
    expect(result.current.panels![0].state).toEqual({ value: 9 })
  })

  it('changes a party value and reloads what follows from it', async () => {
    const { result } = await loaded()
    charactersApi.update.mockResolvedValue({})
    await act(() => result.current.setCharacterValue('c1', 'hp', 3))
    expect(charactersApi.update).toHaveBeenCalledWith('c1', { data: { hp: 3 } })
    expect(api.party).toHaveBeenCalledTimes(2)
  })

  it('reports a failure and can clear it', async () => {
    const { result } = await loaded()
    api.updatePanel.mockRejectedValue(new Error('Campaign is archived'))
    await act(() => result.current.savePanel('a', { title: 'x' }))
    expect(result.current.error).toBe('Campaign is archived')
    act(() => result.current.clearError())
    expect(result.current.error).toBe('')

    api.addPanel.mockRejectedValue(new Error('full'))
    expect(await act(() => result.current.addPanel('note', 'Note'))).toBeNull()
    api.saveLayout.mockRejectedValue(new Error('layout'))
    await act(() => result.current.moveCells([{ id: 'a', x: 5, y: 0, w: 3, h: 3 }]))
    api.removePanel.mockRejectedValue(new Error('remove'))
    await act(() => result.current.removePanel('a'))
    api.reset.mockRejectedValue(new Error('reset'))
    await act(() => result.current.reset('rest'))
    expect(result.current.error).toBe('reset')
    charactersApi.update.mockRejectedValue(new Error('not yours'))
    await act(() => result.current.setCharacterValue('c1', 'hp', 1))
    expect(result.current.error).toBe('not yours')
  })

  it('tells the caller whether each action worked', async () => {
    const { result } = await loaded()
    api.reset.mockResolvedValueOnce({ panels: [panel('a')] })
    expect(await act(() => result.current.reset('scene'))).toBe(true)
    api.reset.mockRejectedValueOnce(new Error('reset'))
    expect(await act(() => result.current.reset('scene'))).toBe(false)
    api.removePanel.mockRejectedValueOnce(new Error('remove'))
    expect(await act(() => result.current.removePanel('a'))).toBe(false)
    charactersApi.update.mockRejectedValueOnce(new Error('no'))
    expect(await act(() => result.current.setCharacterValue('c1', 'hp', 1))).toBe(false)
  })

  it('undoes a panel change the server refused', async () => {
    const { result } = await loaded()
    api.updatePanel.mockRejectedValue(new Error('Campaign is archived'))
    let ok: boolean | undefined
    await act(async () => {
      ok = await result.current.savePanel('a', { state: { value: 5 }, title: 'Fear' })
    })
    expect(ok).toBe(false)
    expect(result.current.panels![0]).toMatchObject({ state: { value: 0 }, title: '' })
    expect(result.current.error).toBe('Campaign is archived')
  })

  it('keeps what a save in the same burst did get through', async () => {
    const { result } = await loaded()
    let refuse!: (reason: Error) => void
    api.updatePanel
      .mockImplementationOnce(() => new Promise((_, reject) => (refuse = reject)))
      .mockResolvedValueOnce(panel('a', { state: { value: 2 } }))
    act(() => {
      void result.current.savePanel('a', { state: { value: 1 } })
    })
    await act(() => result.current.savePanel('a', { state: { value: 2 } }))
    // The first save fails after the second was saved: the board shows the
    // server's value, not the refused one and not the value before both.
    await act(async () => refuse(new Error('late')))
    expect(result.current.panels![0].state).toEqual({ value: 2 })
  })

  it('leaves a move made meanwhile when undoing a refused panel change', async () => {
    const { result } = await loaded()
    let refuse!: (reason: Error) => void
    api.saveLayout.mockResolvedValue(undefined)
    api.updatePanel.mockImplementationOnce(() => new Promise((_, reject) => (refuse = reject)))
    act(() => {
      void result.current.savePanel('a', { title: 'Fear' })
    })
    await act(() => result.current.moveCells([{ id: 'a', x: 0, y: 6, w: 3, h: 3 }]))
    await act(async () => refuse(new Error('no')))
    expect(result.current.panels![0]).toMatchObject({ title: '', y: 6 })
  })

  it('puts panels back where they were when a move is refused', async () => {
    const { result } = await loaded()
    api.saveLayout.mockRejectedValue(new Error('layout'))
    let ok: boolean | undefined
    await act(async () => {
      ok = await result.current.moveCells([
        { id: 'a', x: 0, y: 3, w: 3, h: 3 },
        { id: 'b', x: 3, y: 0, w: 3, h: 3 },
      ])
    })
    expect(ok).toBe(false)
    expect(result.current.panels![0]).toMatchObject({ x: 0, y: 0 })
    expect(result.current.error).toBe('layout')
  })

  it('keeps an earlier move that saved when a later one in the burst is refused', async () => {
    const { result } = await loaded()
    let accept!: () => void
    api.saveLayout
      .mockImplementationOnce(() => new Promise<void>((resolve) => (accept = resolve)))
      .mockRejectedValueOnce(new Error('layout'))
    act(() => {
      void result.current.moveCells([{ id: 'a', x: 0, y: 3, w: 3, h: 3 }])
    })
    await act(() =>
      result.current.moveCells([
        { id: 'a', x: 0, y: 3, w: 3, h: 3 },
        { id: 'b', x: 3, y: 6, w: 3, h: 3 },
      ])
    )
    await act(async () => accept())
    // "a" moved and was saved; "b"'s refused move is undone.
    expect(result.current.panels!.find((p) => p.id === 'a')).toMatchObject({ y: 3 })
    expect(result.current.panels!.find((p) => p.id === 'b')).toMatchObject({ x: 3, y: 0 })
  })

  it('reports a board that will not load', async () => {
    api.get.mockRejectedValue(new Error('Only the campaign GM'))
    const { result } = renderHook(() => useGmScreen('camp'))
    await waitFor(() => expect(result.current.error).toBe('Only the campaign GM'))
  })
})

describe('useGmScreen with live updates', () => {
  beforeEach(() => installLive())
  afterEach(uninstallLive)

  const member = (values: Record<string, unknown>) => ({
    ...party,
    characters: [{ ...party.characters[0], values }],
  })
  const boardChanged = { type: 'gm_screen.updated', campaign_id: 'camp' } as const
  const characterChanged = { type: 'character.updated', id: 'c1', campaign_id: 'camp' } as const
  // Long enough for a change to have been fetched, had it been going to be.
  const settle = () => act(() => new Promise<void>((resolve) => setTimeout(resolve, 400)))

  async function live() {
    const hook = await loaded()
    await waitFor(() => expect(hook.result.current.party.characters).toHaveLength(1))
    sayHello()
    api.get.mockClear()
    api.party.mockClear()
    return hook
  }

  it('shows a value a player changed', async () => {
    const { result } = await live()
    api.party.mockResolvedValue(member({ hp: 0 }))
    tell(characterChanged)
    await waitFor(() => expect(result.current.party.characters[0].values.hp).toBe(0))
    expect(api.get).not.toHaveBeenCalled()
  })

  it('drops a character who left the campaign', async () => {
    const { result } = await live()
    api.party.mockResolvedValue({ ...party, characters: [] })
    tell({ type: 'character.removed', id: 'c1', campaign_id: 'camp' })
    await waitFor(() => expect(result.current.party.characters).toHaveLength(0))
  })

  it('ignores another campaign', async () => {
    await live()
    tell({ ...characterChanged, campaign_id: 'other' }, { ...boardChanged, campaign_id: 'other' })
    await settle()
    expect(api.party).not.toHaveBeenCalled()
    expect(api.get).not.toHaveBeenCalled()
  })

  it('never puts an older value over one the GM is setting', async () => {
    const { result } = await live()
    let saved!: () => void
    charactersApi.update.mockReturnValue(new Promise<void>((resolve) => (saved = resolve)))
    let done!: Promise<boolean>
    act(() => {
      done = result.current.setCharacterValue('c1', 'hp', 5)
    })
    // The player changed something else; the answer still has the old Hit Points.
    api.party.mockResolvedValue(member({ hp: 1, stress: 3 }))
    tell(characterChanged)
    await waitFor(() => expect(result.current.party.characters[0].values.stress).toBe(3))
    expect(result.current.party.characters[0].values.hp).toBe(5)

    api.party.mockResolvedValue(member({ hp: 5, stress: 3, wounded: true }))
    await act(async () => {
      saved()
      expect(await done).toBe(true)
    })
    expect(result.current.party.characters[0].values).toEqual({ hp: 5, stress: 3, wounded: true })
  })

  it('keeps only the latest answer about the party', async () => {
    const { result } = await live()
    let slow!: (value: unknown) => void
    api.party.mockReturnValueOnce(new Promise((resolve) => (slow = resolve)))
    act(() => void result.current.loadParty())
    api.party.mockResolvedValue(member({ hp: 7 }))
    await act(() => result.current.loadParty())
    await act(async () => slow(member({ hp: 2 })))
    expect(result.current.party.characters[0].values.hp).toBe(7)
  })

  it('shows the board as another device left it', async () => {
    const { result } = await live()
    api.get.mockResolvedValue({ panels: [panel('a', { state: { value: 9 } })] })
    tell(boardChanged)
    await waitFor(() => expect(result.current.panels).toHaveLength(1))
    expect(result.current.panels![0].state).toEqual({ value: 9 })
  })

  it('does not fetch the board again for its own changes', async () => {
    await live()
    tell({ ...boardChanged, origin: CLIENT_ID })
    await settle()
    expect(api.get).not.toHaveBeenCalled()
  })

  it('waits for a save here before following another device', async () => {
    const { result } = await live()
    let answer!: (value: Panel) => void
    api.updatePanel.mockReturnValue(new Promise((resolve) => (answer = resolve)))
    act(() => void result.current.savePanel('a', { state: { value: 1 } }))
    api.get.mockResolvedValue({
      panels: [panel('a', { state: { value: 1 } }), panel('b', { x: 3, state: { value: 4 } })],
    })
    tell(boardChanged)
    await settle()
    expect(api.get).not.toHaveBeenCalled()
    expect(result.current.panels![0].state).toEqual({ value: 1 })

    await act(async () => answer(panel('a', { state: { value: 1 } })))
    await waitFor(() => expect(result.current.panels![1].state).toEqual({ value: 4 }))
  })

  it('throws away a board fetched while something was changed here', async () => {
    const { result } = await live()
    let stale!: (value: unknown) => void
    api.get.mockReturnValueOnce(new Promise((resolve) => (stale = resolve)))
    tell(boardChanged)
    await waitFor(() => expect(api.get).toHaveBeenCalledTimes(1))
    api.updatePanel.mockResolvedValue(panel('a', { state: { value: 6 } }))
    await act(async () => void (await result.current.savePanel('a', { state: { value: 6 } })))
    api.get.mockResolvedValue({ panels: [panel('a', { state: { value: 6 } })] })
    await act(async () => stale({ panels: [panel('a', { state: { value: 0 } })] }))
    await waitFor(() => expect(result.current.panels).toHaveLength(1))
    expect(result.current.panels![0].state).toEqual({ value: 6 })
  })

  it('holds the board still under a drag', async () => {
    const { result } = await live()
    api.get.mockResolvedValue({ panels: [panel('a')] })
    act(() => {
      result.current.holdBoard(true)
      result.current.holdBoard(true)
    })
    tell(boardChanged)
    await settle()
    expect(result.current.panels).toHaveLength(2)
    act(() => result.current.holdBoard(false))
    await waitFor(() => expect(result.current.panels).toHaveLength(1))
  })

  it('keeps the board when a refresh fails, without an error', async () => {
    const { result } = await live()
    api.get.mockRejectedValue(new Error('offline'))
    act(() => result.current.holdBoard(true))
    tell(boardChanged)
    await settle()
    act(() => result.current.holdBoard(false))
    await waitFor(() => expect(api.get).toHaveBeenCalled())
    await settle()
    expect(result.current.panels).toHaveLength(2)
    expect(result.current.error).toBe('')
  })
})
