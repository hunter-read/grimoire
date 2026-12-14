import type { Mock } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import WikiHistoryModal from './WikiHistoryModal'

vi.mock('../../../api', () => ({
  campaigns: {
    wikiHistory: vi.fn(),
    wikiRevision: vi.fn(),
    restoreWikiRevision: vi.fn(),
  },
}))

import { campaigns } from '../../../api'

const api = campaigns as unknown as Record<keyof typeof campaigns, Mock>

const PAGE = { id: 'p1', title: 'Waterdeep', body: 'line one\nline two, revised\nline three' }

const HISTORY = {
  page_id: 'p1',
  can_restore: true,
  revisions: [
    {
      id: 'r2',
      title: 'Waterdeep',
      edited_by_id: 'u2',
      edited_by_name: 'Mira',
      created_at: '2026-12-01T10:00:00',
      updated_at: '2026-12-01T10:05:00',
      is_current: true,
    },
    {
      id: 'r1',
      title: 'Waterdeep (draft)',
      edited_by_id: null,
      edited_by_name: null,
      created_at: '2026-11-01T09:00:00',
      updated_at: '2026-11-01T09:00:00',
      is_current: false,
    },
  ],
}

const revision = (id: string, body: string, title = 'Waterdeep') => ({
  id,
  page_id: 'p1',
  title,
  body,
  edited_by_id: null,
  edited_by_name: null,
  created_at: '2026-11-01T09:00:00',
  updated_at: '2026-11-01T09:00:00',
})

function setup(history = HISTORY) {
  api.wikiHistory.mockResolvedValue(history)
  api.wikiRevision.mockImplementation((_c: string, _p: string, id: string) =>
    Promise.resolve(
      id === 'r1'
        ? revision('r1', 'line one\nline two\nline three', 'Waterdeep (draft)')
        : revision('r2', PAGE.body)
    )
  )
  const onRestored = vi.fn()
  const onClose = vi.fn()
  render(<WikiHistoryModal campaignId="c1" page={PAGE} onRestored={onRestored} onClose={onClose} />)
  return { onRestored, onClose }
}

describe('WikiHistoryModal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.spyOn(window, 'confirm').mockReturnValue(true)
  })

  it('opens on the newest earlier version and shows what changed since', async () => {
    setup()
    const diff = await screen.findByTestId('wiki-history-diff')
    const removed = diff.querySelector('[data-kind="remove"]')
    const added = diff.querySelector('[data-kind="add"]')
    expect(removed?.textContent).toContain('line two')
    expect(added?.textContent).toContain('line two, revised')
    expect(api.wikiRevision).toHaveBeenCalledWith('c1', 'p1', 'r1')
    expect(screen.getByText('Title in this version: Waterdeep (draft)')).toBeTruthy()
    expect(screen.getByText(/Unknown editor/)).toBeTruthy()
    expect(screen.getByText(/Mira · current/)).toBeTruthy()
  })

  it('shows a version’s whole text', async () => {
    setup()
    await screen.findByTestId('wiki-history-diff')
    fireEvent.click(screen.getByRole('button', { name: 'Full text' }))
    expect(document.querySelector('pre')?.textContent).toBe('line one\nline two\nline three')
  })

  it('says the current version has no changes, and offers no restore', async () => {
    setup()
    await screen.findByTestId('wiki-history-diff')
    fireEvent.click(screen.getByRole('button', { name: /Mira/ }))
    expect(
      await screen.findByText('This version reads the same as the page does now.')
    ).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Restore this version/ })).toBeNull()
  })

  it('restores a version, then reloads and closes', async () => {
    const { onRestored, onClose } = setup()
    api.restoreWikiRevision.mockResolvedValue({})
    await screen.findByTestId('wiki-history-diff')
    fireEvent.click(screen.getByRole('button', { name: /Restore this version/ }))
    await waitFor(() => expect(onRestored).toHaveBeenCalled())
    expect(api.restoreWikiRevision).toHaveBeenCalledWith('c1', 'p1', 'r1')
    expect(onClose).toHaveBeenCalled()
  })

  it('reports a failed restore and stays open', async () => {
    const { onRestored } = setup()
    api.restoreWikiRevision.mockRejectedValue(new Error('Campaign is archived'))
    await screen.findByTestId('wiki-history-diff')
    fireEvent.click(screen.getByRole('button', { name: /Restore this version/ }))
    expect((await screen.findByRole('alert')).textContent).toBe('Campaign is archived')
    expect(onRestored).not.toHaveBeenCalled()
  })

  it('does nothing when the restore is not confirmed', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    setup()
    await screen.findByTestId('wiki-history-diff')
    fireEvent.click(screen.getByRole('button', { name: /Restore this version/ }))
    expect(api.restoreWikiRevision).not.toHaveBeenCalled()
  })

  it('offers no restore to a reader', async () => {
    setup({ ...HISTORY, can_restore: false })
    await screen.findByTestId('wiki-history-diff')
    expect(screen.queryByRole('button', { name: /Restore this version/ })).toBeNull()
  })

  it('says so when there are no versions yet', async () => {
    setup({ ...HISTORY, revisions: [] })
    expect(await screen.findByText('This page has no earlier versions yet.')).toBeTruthy()
  })

  it('says so when the history cannot be loaded', async () => {
    api.wikiHistory.mockRejectedValue(new Error('nope'))
    render(<WikiHistoryModal campaignId="c1" page={PAGE} onRestored={vi.fn()} onClose={vi.fn()} />)
    expect(await screen.findByText("The page's history couldn't be loaded.")).toBeTruthy()
  })

  it('keeps the list when one version fails to load', async () => {
    api.wikiHistory.mockResolvedValue(HISTORY)
    api.wikiRevision.mockRejectedValue(new Error('gone'))
    render(<WikiHistoryModal campaignId="c1" page={PAGE} onRestored={vi.fn()} onClose={vi.fn()} />)
    expect(await screen.findByText("This version couldn't be loaded.")).toBeTruthy()
    expect(screen.getByRole('button', { name: /Mira/ })).toBeTruthy()
  })

  it('says when two versions are too long to compare', async () => {
    const long = (p: string) => Array.from({ length: 2100 }, (_, i) => `${p}${i}`).join('\n')
    api.wikiHistory.mockResolvedValue(HISTORY)
    api.wikiRevision.mockResolvedValue(revision('r1', long('a')))
    render(
      <WikiHistoryModal
        campaignId="c1"
        page={{ ...PAGE, body: long('b') }}
        onRestored={vi.fn()}
        onClose={vi.fn()}
      />
    )
    expect(await screen.findByText(/too long to compare/)).toBeTruthy()
  })
})
