import type { ComponentProps } from 'react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import type { Mock } from 'vitest'
import { act, fireEvent, render, screen } from '@testing-library/react'
import RecoverablePageEditor from './RecoverablePageEditor'
import { AUTOSAVE_MS, RETRY_MS } from './usePageSaver'
import { setAccessToken } from '../../api/accessToken'
import { draftKey, hasDraft, readDraft } from '../../utils/noteDrafts'

vi.mock('../../api', () => ({
  campaigns: {
    createWikiPage: vi.fn(),
    updateWikiPage: vi.fn(),
    deleteWikiPage: vi.fn(),
    wikiTitles: vi.fn(() => Promise.resolve([])),
  },
}))
vi.mock('./WikiMarkdown', () => ({ default: () => null }))
vi.mock('./wikiMap/MapPicker', () => ({ default: () => null }))
vi.mock('./GrimoireEmbedPicker', () => ({ default: () => null }))

import { campaigns, type Schema } from '../../api'
const api = campaigns as unknown as Record<keyof typeof campaigns, Mock>

type Props = ComponentProps<typeof RecoverablePageEditor>

const campaign = {
  id: 'c1',
  is_gm_campaign: true,
  viewer_is_gm: true,
  gms: [{ user_id: 'u1', display_name: 'gm' }],
  members: [],
} as unknown as Props['campaign']
const page = {
  id: 'p1',
  title: 'Log',
  body: 'Old',
  visibility: 'gm',
  updated_at: 't1',
} as Schema<'WikiPageDetailOut'>
const KEY = draftKey(null, 'c1', 'p1')
const NEW_KEY = draftKey(null, 'c1', null)

const open = (props: Partial<Props> = {}) => {
  const handlers = { onSaved: vi.fn(), onStored: vi.fn(), onCancel: vi.fn() }
  const view = render(
    <RecoverablePageEditor
      campaign={campaign}
      isOwner
      page={page}
      allPages={[]}
      {...handlers}
      {...props}
    />
  )
  return { ...handlers, ...view }
}
const body = () => screen.getByLabelText('Markdown') as HTMLTextAreaElement
const write = (value: string) => fireEvent.change(body(), { target: { value } })
const wait = (ms = AUTOSAVE_MS) => act(() => vi.advanceTimersByTimeAsync(ms))
const click = async (name: string) => {
  fireEvent.click(screen.getByRole('button', { name }))
  await wait(0)
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  localStorage.clear()
  setAccessToken('token')
  api.createWikiPage.mockResolvedValue({ id: 'new', updated_at: 't2' })
  api.updateWikiPage.mockResolvedValue({ id: 'p1', updated_at: 't2' })
  api.deleteWikiPage.mockResolvedValue(undefined)
  vi.stubGlobal(
    'confirm',
    vi.fn(() => true)
  )
})
afterEach(() => {
  setAccessToken(null)
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

describe('autosave', () => {
  it('saves the text once typing pauses, keeping the editor open', async () => {
    const { onSaved, onStored } = open()
    write('New')
    expect(screen.getByText('Unsaved changes')).toBeInTheDocument()
    await wait(AUTOSAVE_MS - 100)
    write('Newer')
    await wait(AUTOSAVE_MS - 100)
    expect(api.updateWikiPage).not.toHaveBeenCalled()
    await wait(100)
    expect(api.updateWikiPage).toHaveBeenCalledExactlyOnceWith('c1', 'p1', {
      body: 'Newer',
      base_body: 'Old',
      autosave: true,
    })
    expect(screen.getByText('Saved')).toBeInTheDocument()
    expect(onStored).toHaveBeenCalledWith({
      id: 'p1',
      changes: { body: 'Newer', updated_at: 't2' },
      created: false,
      open: true,
    })
    expect(onSaved).not.toHaveBeenCalled()
    expect(hasDraft(KEY)).toBe(false)
  })

  it('creates a new page once, for its author only, then updates it', async () => {
    open({ page: null })
    fireEvent.change(screen.getByLabelText('Visibility'), { target: { value: 'group' } })
    await wait()
    expect(api.createWikiPage).not.toHaveBeenCalled()
    write('Notes')
    await wait()
    expect(api.createWikiPage).toHaveBeenCalledExactlyOnceWith(
      'c1',
      expect.objectContaining({ body: 'Notes', visibility: 'gm', autosave: true })
    )
    // Sharing it is still to come, and Save is what does it.
    await click('Save')
    expect(api.createWikiPage).toHaveBeenCalledTimes(1)
    expect(api.updateWikiPage).toHaveBeenCalledWith(
      'c1',
      'new',
      expect.objectContaining({ visibility: 'group' })
    )
  })

  it('does not create a second page when Save is pressed mid-autosave', async () => {
    let answer: (created: unknown) => void = () => {}
    api.createWikiPage.mockReturnValue(new Promise((resolve) => (answer = resolve)))
    const { onSaved } = open({ page: null })
    write('Notes')
    await wait()
    await click('Save')
    await act(async () => answer({ id: 'new' }))
    expect(api.createWikiPage).toHaveBeenCalledTimes(1)
    expect(api.updateWikiPage).toHaveBeenCalledTimes(1)
    expect(onSaved).toHaveBeenCalled()
  })

  it('waits for the title to be finished before renaming the page', async () => {
    open()
    const title = screen.getByLabelText('Page title')
    fireEvent.change(title, { target: { value: 'Session' } })
    await wait()
    expect(api.updateWikiPage).not.toHaveBeenCalled()
    fireEvent.blur(title)
    await wait()
    expect(api.updateWikiPage).toHaveBeenCalledWith('c1', 'p1', {
      title: 'Session',
      autosave: true,
    })
  })

  it.each([
    ['a shared page', { page: { ...page, visibility: 'group' } }],
    [
      'a page shared from the list meanwhile',
      { allPages: [{ id: 'p1', title: 'Log', visibility: 'group' }] as Props['allPages'] },
    ],
  ])('keeps a draft of %s instead, until Save', async (_name, props) => {
    open(props)
    write('The king is dead')
    await wait()
    expect(api.updateWikiPage).not.toHaveBeenCalled()
    expect(screen.getByText(/Draft kept in this browser/)).toBeInTheDocument()
    expect(readDraft(KEY)).toMatchObject({ fields: { body: 'The king is dead' }, updatedAt: 't1' })
    await click('Save')
    expect(api.updateWikiPage).toHaveBeenCalled()
    expect(hasDraft(KEY)).toBe(false)
  })

  it('keeps the draft when saving fails, and tries again', async () => {
    api.updateWikiPage.mockRejectedValueOnce(new Error('Offline'))
    open()
    write('New')
    await wait()
    expect(screen.getByText('Not saved')).toBeInTheDocument()
    expect(screen.getByText('Offline')).toBeInTheDocument()
    expect(readDraft(KEY)).not.toBeNull()
    await wait(RETRY_MS)
    expect(api.updateWikiPage).toHaveBeenCalledTimes(2)
    expect(screen.queryByText('Offline')).toBeNull()
  })

  it('tries again at the next pause when the user types on after a failure', async () => {
    api.updateWikiPage.mockRejectedValueOnce(new Error('Offline'))
    open()
    write('New')
    await wait()
    write('Newer')
    await wait()
    expect(api.updateWikiPage).toHaveBeenCalledTimes(2)
  })

  it('leaves the rest to Save once other people can see the page', async () => {
    api.updateWikiPage.mockRejectedValueOnce(Object.assign(new Error('No'), { status: 409 }))
    open()
    write('New')
    await wait()
    expect(screen.getByRole('alert')).toHaveTextContent('Other people can see this page now')
    write('Newer')
    await wait(RETRY_MS)
    expect(api.updateWikiPage).toHaveBeenCalledTimes(1)
  })

  it('compares with the text as the player typed it, pipes and all', async () => {
    open({ isOwner: false })
    write('a ||b||')
    await wait()
    write('a ||b|| c')
    await wait()
    expect(api.updateWikiPage).toHaveBeenLastCalledWith(
      'c1',
      'p1',
      expect.objectContaining({ base_body: 'a ||b||' })
    )
  })

  it('stops when the page was changed somewhere else, until Save', async () => {
    api.updateWikiPage.mockRejectedValueOnce(Object.assign(new Error('Changed'), { status: 412 }))
    open()
    write('New')
    await wait()
    expect(screen.getByRole('alert')).toHaveTextContent('changed somewhere else')
    write('Newer')
    await wait(RETRY_MS)
    expect(api.updateWikiPage).toHaveBeenCalledTimes(1)
    await click('Save')
    expect(api.updateWikiPage.mock.lastCall![2]).not.toHaveProperty('base_body')
  })

  it('saves what is left when the editor is closed by moving on', async () => {
    const { unmount, onStored } = open()
    write('New')
    unmount()
    await wait(0)
    expect(api.updateWikiPage).toHaveBeenCalledTimes(1)
    expect(onStored).toHaveBeenCalledWith(expect.objectContaining({ open: false }))
    expect(hasDraft(KEY)).toBe(false)
  })

  it('saves nothing after signing out', async () => {
    const { unmount } = open()
    write('New')
    setAccessToken(null)
    unmount()
    await wait(0)
    expect(api.updateWikiPage).not.toHaveBeenCalled()
  })
})

describe('Ctrl+S', () => {
  it('saves and keeps the editor open', async () => {
    const { onSaved, onStored } = open({ page: { ...page, visibility: 'group' } })
    write('New')
    const notPrevented = fireEvent.keyDown(body(), { key: 's', ctrlKey: true })
    await wait(0)
    expect(notPrevented).toBe(false)
    expect(api.updateWikiPage).toHaveBeenCalledTimes(1)
    expect(onStored).toHaveBeenCalled()
    expect(onSaved).not.toHaveBeenCalled()
    expect(body()).toHaveValue('New')
  })
})

describe('Cancel', () => {
  it('puts an autosaved page back as it was', async () => {
    const { onCancel } = open()
    write('New')
    await wait()
    await click('Cancel')
    expect(confirm).toHaveBeenCalled()
    expect(api.updateWikiPage).toHaveBeenLastCalledWith('c1', 'p1', {
      title: 'Log',
      body: 'Old',
      icon: '',
      icon_color: '',
      base_body: 'New',
    })
    expect(onCancel).toHaveBeenCalledWith(null)
  })

  it('deletes a new page that autosave created', async () => {
    const { onCancel } = open({ page: null })
    write('Notes')
    await wait()
    await click('Cancel')
    expect(api.deleteWikiPage).toHaveBeenCalledWith('c1', 'new')
    expect(onCancel).toHaveBeenCalledWith('new')
  })

  it('stays in the editor when the user thinks better of it', async () => {
    vi.mocked(confirm).mockReturnValue(false)
    const { onCancel } = open()
    write('New')
    await click('Cancel')
    expect(onCancel).not.toHaveBeenCalled()
    expect(readDraft(KEY)).not.toBeNull()
  })

  it('leaves text written elsewhere since alone', async () => {
    const { onCancel } = open()
    write('New')
    await wait()
    api.updateWikiPage.mockRejectedValueOnce(Object.assign(new Error('Changed'), { status: 412 }))
    await click('Cancel')
    expect(onCancel).toHaveBeenCalled()
  })

  it('stays open when the changes could not be undone', async () => {
    const { onCancel } = open()
    write('New')
    await wait()
    api.updateWikiPage.mockRejectedValueOnce(new Error('Offline'))
    await click('Cancel')
    expect(onCancel).not.toHaveBeenCalled()
    expect(screen.getByText('Offline')).toBeInTheDocument()
  })
})

describe('draft recovery', () => {
  const leaveDraft = async (props: Partial<Props> = {}) => {
    setAccessToken(null)
    const { unmount } = open(props)
    write('Lost words')
    unmount()
    await wait(0)
    setAccessToken('token')
  }

  it('offers an unsaved edit back, and saves it once restored', async () => {
    await leaveDraft()
    open()
    expect(screen.getByText('Unsaved changes to "Log"')).toBeInTheDocument()
    expect(screen.getByText('Lost words')).toBeInTheDocument()
    expect(screen.queryByText(/replaces newer text/)).toBeNull()
    await click('Restore draft')
    expect(body()).toHaveValue('Lost words')
    await wait()
    expect(api.updateWikiPage).toHaveBeenCalledWith(
      'c1',
      'p1',
      expect.objectContaining({ body: 'Lost words', base_body: 'Old' })
    )
    expect(hasDraft(KEY)).toBe(false)
  })

  it('opens the page as saved when the draft is discarded', async () => {
    await leaveDraft()
    open()
    await click('Discard draft')
    expect(body()).toHaveValue('Old')
    expect(hasDraft(KEY)).toBe(false)
  })

  it('says when the page has been saved since', async () => {
    await leaveDraft()
    open({ page: { ...page, updated_at: 't9' } })
    expect(screen.getByText(/replaces newer text/)).toBeInTheDocument()
  })

  it('drops a draft the page already matches', async () => {
    await leaveDraft()
    open({ page: { ...page, body: 'Lost words' } })
    expect(body()).toHaveValue('Lost words')
    expect(hasDraft(KEY)).toBe(false)
  })

  // New Page pressed again: the editor is remounted while the first page is
  // still being saved. Offering that text back would create it a second time.
  it('does not offer back a new page that is being saved', async () => {
    const props = { campaign, isOwner: true, page: null, allPages: [] }
    const handlers = { onSaved: vi.fn(), onCancel: vi.fn() }
    const { rerender } = render(<RecoverablePageEditor key="1" {...props} {...handlers} />)
    write('First')
    rerender(<RecoverablePageEditor key="2" {...props} {...handlers} />)
    expect(body()).toHaveValue('')
    await wait()
    expect(api.createWikiPage).toHaveBeenCalledTimes(1)
    expect(hasDraft(NEW_KEY)).toBe(false)
  })

  it('keeps that page apart from the next one when saving it fails', async () => {
    api.createWikiPage.mockRejectedValue(new Error('Offline'))
    const props = { campaign, isOwner: true, page: null, allPages: [] }
    const handlers = { onSaved: vi.fn(), onCancel: vi.fn() }
    const { rerender, unmount } = render(<RecoverablePageEditor key="1" {...props} {...handlers} />)
    write('First')
    rerender(<RecoverablePageEditor key="2" {...props} {...handlers} />)
    write('Second')
    unmount()
    await wait(0)
    open({ page: null })
    const offered = [screen.getByText(/^(First|Second)$/).textContent]
    await click('Discard draft')
    offered.push(screen.getByText(/^(First|Second)$/).textContent)
    expect(offered.sort()).toEqual(['First', 'Second'])
    await click('Discard draft')
    expect(body()).toHaveValue('')
  })

  it('brings a new page back as the type it was', async () => {
    await leaveDraft({ page: null, defaultPageType: 'map' })
    expect(hasDraft(NEW_KEY)).toBe(true)
    open({ page: null })
    await click('Restore draft')
    await wait()
    expect(api.createWikiPage).toHaveBeenCalledWith(
      'c1',
      expect.objectContaining({ page_type: 'map', body: 'Lost words' })
    )
    expect(hasDraft(NEW_KEY)).toBe(false)
  })
})
