import type { Mock } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import WikiTrashModal from './WikiTrashModal'

vi.mock('../../../api', () => ({
  campaigns: {
    wikiTrash: vi.fn(),
    restoreWikiTrash: vi.fn(),
    purgeWikiTrash: vi.fn(),
  },
}))

import { campaigns } from '../../../api'

const api = campaigns as unknown as Record<keyof typeof campaigns, Mock>

const item = (over: Record<string, unknown> = {}) => ({
  id: 'p1',
  title: 'Lost notes',
  page_type: 'note',
  visibility: 'group',
  icon: null,
  icon_color: null,
  created_by_name: 'Mira',
  deleted_by_name: 'Mira',
  deleted_at: '2026-12-01T10:00:00',
  expires_at: '2026-12-31T10:00:00',
  can_restore: true,
  can_purge: true,
  ...over,
})

function setup(items = [item()], canWrite = true) {
  api.wikiTrash.mockResolvedValue(items)
  const onRestored = vi.fn()
  const onClose = vi.fn()
  render(
    <WikiTrashModal campaignId="c1" canWrite={canWrite} onRestored={onRestored} onClose={onClose} />
  )
  return { onRestored, onClose }
}

describe('WikiTrashModal', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.spyOn(window, 'confirm').mockReturnValue(true)
  })

  it('lists trashed pages with who deleted them and when they go for good', async () => {
    setup([item(), item({ id: 'p2', title: 'Old map', page_type: 'map', deleted_by_name: null })])
    expect(await screen.findByText('Lost notes')).toBeTruthy()
    expect(screen.getByText(/Deleted by Mira/)).toBeTruthy()
    expect(screen.getAllByText(/gone for good/)).toHaveLength(2)
    expect(screen.getByText(/^Deleted (?!by|pages)/)).toBeTruthy()
  })

  it('restores a page and opens it', async () => {
    const { onRestored, onClose } = setup()
    api.restoreWikiTrash.mockResolvedValue({})
    fireEvent.click(await screen.findByRole('button', { name: 'Restore: Lost notes' }))
    await waitFor(() => expect(onRestored).toHaveBeenCalledWith('p1'))
    expect(api.restoreWikiTrash).toHaveBeenCalledWith('c1', 'p1')
    expect(onClose).toHaveBeenCalled()
  })

  it('deletes a page for good once confirmed', async () => {
    setup()
    api.purgeWikiTrash.mockResolvedValue(undefined)
    fireEvent.click(await screen.findByRole('button', { name: 'Delete forever: Lost notes' }))
    expect(await screen.findByText('The trash is empty.')).toBeTruthy()
    expect(api.purgeWikiTrash).toHaveBeenCalledWith('c1', 'p1')
  })

  it('keeps a page when the delete is not confirmed', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(false)
    setup()
    fireEvent.click(await screen.findByRole('button', { name: 'Delete forever: Lost notes' }))
    expect(api.purgeWikiTrash).not.toHaveBeenCalled()
  })

  it('reports a failed restore', async () => {
    const { onRestored } = setup()
    api.restoreWikiTrash.mockRejectedValue(new Error('Not authorised'))
    fireEvent.click(await screen.findByRole('button', { name: 'Restore: Lost notes' }))
    expect((await screen.findByRole('alert')).textContent).toBe('Not authorised')
    expect(onRestored).not.toHaveBeenCalled()
  })

  it('offers only what the server allows', async () => {
    setup([item({ can_restore: false, can_purge: false })])
    await screen.findByText('Lost notes')
    expect(screen.queryByRole('button', { name: /Restore/ })).toBeNull()
    expect(screen.queryByRole('button', { name: /Delete forever/ })).toBeNull()
  })

  it('is read-only on an archived campaign', async () => {
    setup([item()], false)
    await screen.findByText('Lost notes')
    expect(screen.queryByRole('button', { name: /Restore/ })).toBeNull()
  })

  it('says so when the trash cannot be loaded', async () => {
    api.wikiTrash.mockRejectedValue(new Error('nope'))
    render(<WikiTrashModal campaignId="c1" canWrite onRestored={vi.fn()} onClose={vi.fn()} />)
    expect(await screen.findByText("The trash couldn't be loaded.")).toBeTruthy()
  })
})
