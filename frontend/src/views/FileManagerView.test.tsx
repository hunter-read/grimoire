import { describe, it, expect, vi, beforeEach, type Mock } from 'vitest'
import { render, screen, waitFor, within, fireEvent, act } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import FileManagerView from './FileManagerView'
import { files as filesApi } from '../api'
import { useAuth } from '../context/AuthContext'

type Fixture = Record<string, unknown>

const mockFiles = filesApi as unknown as Record<keyof typeof filesApi, Mock>
const mockUseAuth = vi.mocked(useAuth) as unknown as Mock

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k: string, o?: object) => (o ? `${k}:${JSON.stringify(o)}` : k) }),
}))
vi.mock('react-router-dom', () => ({ useNavigate: () => vi.fn() }))
vi.mock('../context/AuthContext', () => ({ useAuth: vi.fn() }))
vi.mock('../api', () => ({
  // The scan-status poller behind the rescan controls uses the default export,
  // and the preview modal builds media URLs — both reachable from this view.
  default: {
    get: vi.fn(() => Promise.resolve({ running: false })),
    post: vi.fn(() => Promise.resolve({})),
  },
  mediaUrl: (path: string) => `/api${path}`,
  bookPageUrl: (id: string, page: number) => `/api/books/${id}/page/${page}`,
  files: {
    browse: vi.fn(),
    move: vi.fn(),
    rename: vi.fn(),
    createFolder: vi.fn(),
    setMarkers: vi.fn(),
    deleteFolder: vi.fn(),
    deleteEntry: vi.fn(),
    folderContents: vi.fn(),
    scaffold: vi.fn(),
    record: vi.fn(),
  },
}))
const uploadQueue = {
  items: [] as Fixture[],
  counts: { queued: 0, uploading: 0, done: 0, error: 0, cancelled: 0 },
  inFlight: 0,
  enqueue: vi.fn(),
  retry: vi.fn(),
  retryFailed: vi.fn(),
  cancel: vi.fn(),
  cancelAll: vi.fn(),
  clearCompleted: vi.fn(),
}
vi.mock('../hooks/useUploadQueue', () => ({ default: () => uploadQueue }))
// Stubbed so the assertion is about what this view *asks for* — the scope and
// folder it hands the picker. The picker's own tests cover the format choice
// and the URL it builds from those params.
vi.mock('../components/DownloadArchiveModal', () => ({
  default: ({
    title,
    params,
    onClose,
  }: {
    title: string
    params: unknown
    onClose: () => void
  }) => (
    <div data-testid="download-modal">
      <span data-testid="download-title">{title}</span>
      <span data-testid="download-params">{JSON.stringify(params)}</span>
      <button onClick={onClose}>close-download</button>
    </div>
  ),
}))
vi.mock('../components/BulkEditModal', () => ({
  default: ({
    items,
    onSaved,
  }: {
    items: { title?: string }[]
    onSaved: (edited: Record<string, unknown>) => void
  }) => (
    <div data-testid="metadata-modal">
      <span data-testid="metadata-title">{items[0]?.title}</span>
      <button onClick={() => onSaved({})}>save-metadata</button>
    </div>
  ),
}))

// Entry paths are built from the folder being listed, so each pane's rows carry
// that pane's own paths — the difference that makes a cross-pane move assertion
// meaningful.
// Rows here stand in for `books/` children, which is where a container kind is
// actually read — so the capability flag defaults on, and a case about a folder
// that cannot take one overrides it.
const folder = (name: string, parent = 'books', extra: Fixture = {}) => ({
  name,
  path: `${parent}/${name}`,
  is_dir: true,
  child_count: 2,
  nsfw: false,
  container_kind: null,
  accepts_container_kind: true,
  accepts_frames_marker: false,
  ...extra,
})

const file = (name: string, parent = 'books', extra: Fixture = {}) => ({
  name,
  path: `${parent}/${name}`,
  is_dir: false,
  size: 1024,
  record_id: 'rec-1',
  title: name,
  collection: 'books',
  is_missing: false,
  ...extra,
})

function browseResult(entries: Fixture[], path = 'books', extra: Fixture = {}) {
  return { path, parent: '', writable: true, entries, singletons_taken: {}, ...extra }
}

// Move the primary pane off the library root by opening a folder in it. The
// root offers no upload or new-folder button — every write API refuses the
// empty path it is represented by — so a case about those actions has to stand
// somewhere they can work. The pane tracks its own path, so this navigates for
// real rather than faking the listing's `path`.
async function openFolderInPane(name = 'core') {
  const pane = await screen.findByTestId('file-pane-primary')
  fireEvent.doubleClick(within(pane).getByTestId(`entry-${name}`))
  await screen.findByTestId('upload-primary')
}

beforeEach(() => {
  vi.clearAllMocks()
  uploadQueue.items = []
  mockUseAuth.mockReturnValue({ user: { role: 'admin' } })
  // Each pane must echo back its own path: the destination of a cross-pane move
  // is the *other* pane's current folder, so a shared response would make the
  // move look like it targeted the source.
  // The view anchors on the library root, but almost every case here is about
  // acting on a *books* row, so the root listing stands in for `books/` and its
  // rows carry books/ paths. Only the row paths are faked that way — the path
  // browse is *called* with is untouched, so assertions about where the pane is
  // anchored stay honest.
  mockFiles.browse.mockImplementation((path: string) =>
    Promise.resolve(
      browseResult([folder('core', path || 'books'), file('bestiary.pdf', path || 'books')], path)
    )
  )
})

describe('FileManagerView', () => {
  it('blocks non-admins', async () => {
    mockUseAuth.mockReturnValue({ user: { role: 'gm' } })
    render(<FileManagerView />)
    // The panes are not rendered, so no file listing or action reaches a
    // non-admin. (The backend is the real gate — every /files route is
    // admin-only — so this is defence in depth, not the only check.)
    expect(screen.getByText('files.adminOnly')).toBeInTheDocument()
    expect(screen.queryByTestId('file-pane-primary')).not.toBeInTheDocument()
  })

  it('opens with a single pane', async () => {
    render(<FileManagerView />)
    await screen.findByTestId('file-pane-primary')
    // Two panes are a tool for a specific job, not the default way to look at a
    // library — the split only appears once a folder is pinned.
    expect(screen.queryByTestId('file-pane-secondary')).not.toBeInTheDocument()
    expect(screen.getByTestId('split-none')).toBeInTheDocument()
  })

  it('pins a folder into a second pane on the chosen edge', async () => {
    render(<FileManagerView />)
    await pinRight()

    expect(await screen.findByTestId('file-pane-secondary')).toBeInTheDocument()
    expect(screen.getByTestId('split-right')).toBeInTheDocument()
    await waitFor(() => expect(filesApi.browse).toHaveBeenCalledWith('books/core'))
  })

  it.each(['right', 'left', 'top', 'bottom'])('pins to the %s edge', async (edge) => {
    render(<FileManagerView />)
    await openMenuOn('core')
    await openSubmenu('pin-submenu')
    await userEvent.click(await screen.findByTestId(`pin-${edge}`))
    expect(await screen.findByTestId(`split-${edge}`)).toBeInTheDocument()
  })

  it('closes the second pane and returns to one', async () => {
    render(<FileManagerView />)
    await pinRight()

    await userEvent.click(screen.getByTestId('close-pane-secondary'))

    expect(screen.queryByTestId('file-pane-secondary')).not.toBeInTheDocument()
    expect(screen.getByTestId('split-none')).toBeInTheDocument()
  })

  it('offers no pin action once a second pane is open', async () => {
    render(<FileManagerView />)
    await pinRight()

    await openMenuOn('core')
    // There is only ever one second pane; offering to pin again would be a lie.
    expect(screen.queryByTestId('pin-submenu')).not.toBeInTheDocument()
  })

  it('offers no close button when there is only one pane', async () => {
    render(<FileManagerView />)
    await screen.findByTestId('file-pane-primary')
    // Nothing to close down to — the × only appears once a split exists.
    expect(screen.queryByTestId('close-pane-primary')).not.toBeInTheDocument()
  })

  it('marks indexed files so the stakes of a move are visible', async () => {
    render(<FileManagerView />)
    const pane = await screen.findByTestId('file-pane-primary')
    expect(within(pane).getAllByText('files.indexed').length).toBeGreaterThan(0)
  })

  it('moves the selection across panes and reports the count', async () => {
    mockFiles.move.mockResolvedValue({ moved: [{}], skipped: [], count: 1 })
    render(<FileManagerView />)
    await pinRight()

    const pane = screen.getByTestId('file-pane-primary')
    await userEvent.click(within(pane).getByTestId('entry-bestiary.pdf'))
    await userEvent.click(screen.getByTitle('files.moveAcrossHint'))

    // The conflict policy is applied by the api wrapper's default, so the view
    // passes only the paths and the destination pane's folder.
    await waitFor(() =>
      expect(filesApi.move).toHaveBeenCalledWith(['books/bestiary.pdf'], 'books/core')
    )
    expect(await screen.findByRole('status')).toHaveTextContent('files.movedCount')
  })

  it('surfaces the reason when every item is refused', async () => {
    mockFiles.move.mockResolvedValue({
      moved: [],
      skipped: [
        { path: 'books/bestiary.pdf', reason: 'A file named that exists', code: 'conflict' },
      ],
      count: 0,
    })
    render(<FileManagerView />)
    await pinRight()

    const pane = screen.getByTestId('file-pane-primary')
    await userEvent.click(within(pane).getByTestId('entry-bestiary.pdf'))
    await userEvent.click(screen.getByTitle('files.moveAcrossHint'))

    expect(await screen.findByRole('status')).toHaveTextContent('A file named that exists')
  })

  it('reports a failed move instead of failing silently', async () => {
    mockFiles.move.mockRejectedValue(new Error('Library is read-only'))
    render(<FileManagerView />)
    await pinRight()

    const pane = screen.getByTestId('file-pane-primary')
    await userEvent.click(within(pane).getByTestId('entry-bestiary.pdf'))
    await userEvent.click(screen.getByTitle('files.moveAcrossHint'))

    expect(await screen.findByRole('status')).toHaveTextContent('Library is read-only')
  })

  it('hides the move fallback until something is selected', async () => {
    render(<FileManagerView />)
    await screen.findByTestId('file-pane-primary')
    // Dragging is the primary gesture; the button is a fallback that would be
    // dead UI with nothing selected — and meaningless with only one pane.
    expect(screen.queryByTitle('files.moveAcrossHint')).not.toBeInTheDocument()
    expect(filesApi.move).not.toHaveBeenCalled()
  })

  it('creates a folder with the chosen container kind', async () => {
    // `category_host` on the row is what says its children are system folders —
    // the depth a container kind is read at. Without it the new folder would be
    // a category, and the modal offers no kind at all (see the case below).
    mockFiles.browse.mockImplementation((path: string) =>
      Promise.resolve(
        browseResult([folder('core', path || 'books', { category_host: true })], path)
      )
    )
    mockFiles.createFolder.mockResolvedValue({ path: 'books/New', container_kind: 'parent' })
    render(<FileManagerView />)
    // Creating a folder is a right-click action on the folder it goes inside.
    await openMenuOn('core')
    await userEvent.click(screen.getByText('files.newFolderInside'))
    await userEvent.type(screen.getByLabelText('files.folderName'), 'Publishers')
    await userEvent.selectOptions(screen.getByLabelText('files.containerKind'), 'parent')
    await userEvent.click(screen.getByText('files.create'))

    await waitFor(() =>
      expect(filesApi.createFolder).toHaveBeenCalledWith('books/core', 'Publishers', {
        containerKind: 'parent',
        nsfw: false,
        framesContainer: false,
      })
    )
  })

  it('offers no container kind for a folder created inside a category', async () => {
    // `core` is a category folder: its children are books, not game systems, so
    // marking one a container would invent a sibling system out of a shelf.
    render(<FileManagerView />)
    await openMenuOn('core')
    await userEvent.click(screen.getByText('files.newFolderInside'))

    expect(screen.queryByLabelText('files.containerKind')).not.toBeInTheDocument()
  })

  // The context menu is where rename, marker changes, and folder deletion live.
  // Opening it requires a right-click on a row.
  async function openMenuOn(name: string, pane = 'primary') {
    const target = await screen.findByTestId(`file-pane-${pane}`)
    fireEvent.contextMenu(within(target).getByTestId(`entry-${name}`), {
      clientX: 10,
      clientY: 10,
    })
  }

  // Actions on the folder a pane is *showing* live in its toolbar, since the
  // right-click menu can only ever act on a row.
  describe('the pane toolbar', () => {
    it('uploads files into the folder the pane is showing', async () => {
      render(<FileManagerView />)
      await openFolderInPane()
      await userEvent.click(await screen.findByTestId('upload-primary'))
      await userEvent.click(await screen.findByTestId('upload-files-primary'))
      const f = new File(['x'], 'a.pdf', { type: 'application/pdf' })
      fireEvent.change(screen.getByTestId('file-input'), { target: { files: [f] } })

      // The folder the pane is showing, not a guess and not the root.
      await waitFor(() =>
        expect(uploadQueue.enqueue).toHaveBeenCalledWith(expect.any(Array), 'books/core')
      )
    })

    it('uploads a folder into the folder the pane is showing', async () => {
      render(<FileManagerView />)
      await openFolderInPane()
      await userEvent.click(await screen.findByTestId('upload-primary'))
      await userEvent.click(await screen.findByTestId('upload-folder-primary'))
      const f = new File(['x'], 'a.pdf', { type: 'application/pdf' })
      fireEvent.change(screen.getByTestId('folder-input'), { target: { files: [f] } })
      await waitFor(() =>
        expect(uploadQueue.enqueue).toHaveBeenCalledWith(expect.any(Array), 'books/core')
      )
    })

    it('keeps the two upload choices behind one button', async () => {
      render(<FileManagerView />)
      await openFolderInPane()
      // Closed, the toolbar spends one button's width on the verb rather than
      // two on its variants.
      expect(screen.queryByTestId('upload-files-primary')).not.toBeInTheDocument()
      await userEvent.click(screen.getByTestId('upload-primary'))
      expect(await screen.findByTestId('upload-files-primary')).toBeInTheDocument()
      expect(screen.getByTestId('upload-folder-primary')).toBeInTheDocument()
    })

    it('scaffolds categories when the pane sits inside a system folder', async () => {
      // The gap this closes: navigating *into* a system folder leaves no row to
      // right-click, so the action was unreachable exactly where it is wanted.
      mockFiles.browse.mockImplementation((path: string) =>
        Promise.resolve(browseResult([], path, { category_host: true }))
      )
      mockFiles.scaffold.mockResolvedValue({ path: '', created: ['Core'], existing: [] })
      render(<FileManagerView />)
      await userEvent.click(await screen.findByTestId('scaffold-primary'))
      await waitFor(() => expect(filesApi.scaffold).toHaveBeenCalledWith(''))
    })

    it('hides the categories button where categories do not belong', async () => {
      render(<FileManagerView />)
      // The default listing is the library root, which holds systems.
      await screen.findByTestId('file-pane-primary')
      expect(screen.queryByTestId('scaffold-primary')).not.toBeInTheDocument()
    })

    it('hides every write action on a read-only mount', async () => {
      mockFiles.browse.mockImplementation((path: string) =>
        Promise.resolve(browseResult([], path, { writable: false, category_host: true }))
      )
      render(<FileManagerView />)
      await screen.findByTestId('file-pane-primary')
      // The API would refuse all three, so none is offered.
      expect(screen.queryByTestId('upload-primary')).not.toBeInTheDocument()
      expect(screen.queryByTestId('scaffold-primary')).not.toBeInTheDocument()
      expect(screen.queryByTestId('new-folder-primary')).not.toBeInTheDocument()
    })

    it('gives each pane its own buttons, targeting its own folder', async () => {
      render(<FileManagerView />)
      await pinRight()
      await userEvent.click(await screen.findByTestId('upload-secondary'))
      await userEvent.click(await screen.findByTestId('upload-files-secondary'))
      const f = new File(['x'], 'a.pdf', { type: 'application/pdf' })
      fireEvent.change(screen.getByTestId('file-input'), { target: { files: [f] } })
      // The second pane is pinned to books/core, not the root the first shows.
      await waitFor(() =>
        expect(uploadQueue.enqueue).toHaveBeenCalledWith(expect.any(Array), 'books/core')
      )
    })
  })

  // Multi-choice actions (pin edges, container kinds) live behind a submenu so
  // the top level stays scannable; open it before clicking a leaf.
  async function openSubmenu(testId: string) {
    await userEvent.click(await screen.findByTestId(testId))
  }

  async function pinRight() {
    await openMenuOn('core')
    await openSubmenu('pin-submenu')
    await userEvent.click(await screen.findByTestId('pin-right'))
    return screen.findByTestId('file-pane-secondary')
  }

  it('creates a folder in the pane\u2019s own folder from the breadcrumb button', async () => {
    // The right-click route needs a folder to click on, which an empty folder
    // does not have — so the pane carries its own "new folder here" button.
    mockFiles.createFolder.mockResolvedValue({ path: 'books/core/New' })
    render(<FileManagerView />)
    await openFolderInPane()

    await userEvent.click(await screen.findByTestId('new-folder-primary'))
    const input = await screen.findByLabelText('files.folderName')
    await userEvent.type(input, 'Homebrew')
    await userEvent.click(screen.getByRole('button', { name: 'files.create' }))

    await waitFor(() =>
      // The button always means "here" — the folder the pane is showing.
      expect(filesApi.createFolder).toHaveBeenCalledWith(
        'books/core',
        'Homebrew',
        expect.anything()
      )
    )
  })

  it('hides the new-folder button at the library root', async () => {
    // The root already holds the collections, and `create_folder` refuses the
    // empty parent path, so the button would only ever produce an error.
    render(<FileManagerView />)
    await screen.findByTestId('file-pane-primary')
    expect(screen.queryByTestId('new-folder-primary')).not.toBeInTheDocument()
  })

  it('hides the new-folder button on a read-only mount', async () => {
    mockFiles.browse.mockImplementation((path: string) =>
      Promise.resolve(browseResult([folder('core', path)], path, { writable: false }))
    )
    render(<FileManagerView />)
    await screen.findByTestId('file-pane-primary')

    // The API would refuse the write, so the affordance is not offered.
    expect(screen.queryByTestId('new-folder-primary')).not.toBeInTheDocument()
  })

  it('reloads the folder a new folder landed in, even when it was collapsed', async () => {
    // The bug: refresh only re-read folders already on screen, so a folder
    // created inside a collapsed parent never appeared until a manual refresh.
    mockFiles.createFolder.mockResolvedValue({ path: 'books/core/New' })
    render(<FileManagerView />)
    await openMenuOn('core')
    await userEvent.click(screen.getByText('files.newFolderInside'))
    const input = await screen.findByLabelText('files.folderName')
    await userEvent.type(input, 'Maps')
    mockFiles.browse.mockClear()
    await userEvent.click(screen.getByRole('button', { name: 'files.create' }))

    await waitFor(() => expect(filesApi.browse).toHaveBeenCalledWith('books/core'))
  })

  it('offers a scoped rescan from the context menu', async () => {
    render(<FileManagerView />)
    await openMenuOn('core')

    await userEvent.click(await screen.findByTestId('rescan-entry'))
    // The mode modal owns the actual request; opening it with the row's path is
    // this view's job.
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('downloads a folder through the shared format picker', async () => {
    render(<FileManagerView />)
    await openMenuOn('core')

    await userEvent.click(await screen.findByTestId('download-folder'))

    // library_folder, not book_folder: the file manager browses the filesystem,
    // so the archive must be the folder as it sits on disk — loose, unindexed
    // files included — rather than the subset with DB rows.
    expect(JSON.parse(screen.getByTestId('download-params').textContent)).toEqual({
      type: 'library_folder',
      folder: 'books/core',
    })
    expect(screen.getByTestId('download-title')).toHaveTextContent('books/core')
  })

  it('offers the folder download only on folders', async () => {
    render(<FileManagerView />)

    await openMenuOn('bestiary.pdf')
    // A single file is not an archive scope; downloading one is the file's own
    // affordance, not this menu's.
    expect(screen.queryByTestId('download-folder')).not.toBeInTheDocument()

    await openMenuOn('core')
    expect(await screen.findByTestId('download-folder')).toBeInTheDocument()
  })

  it('closes the download picker without leaving it mounted', async () => {
    render(<FileManagerView />)
    await openMenuOn('core')
    await userEvent.click(await screen.findByTestId('download-folder'))

    await userEvent.click(screen.getByText('close-download'))

    expect(screen.queryByTestId('download-modal')).not.toBeInTheDocument()
  })

  it('previews an indexed file but not a folder', async () => {
    render(<FileManagerView />)

    await openMenuOn('core')
    expect(screen.queryByTestId('preview-entry')).not.toBeInTheDocument()

    await openMenuOn('bestiary.pdf')
    expect(await screen.findByTestId('preview-entry')).toBeInTheDocument()
  })

  it('opens the preview modal with the loaded record', async () => {
    mockFiles.record.mockResolvedValue({ id: 'rec-1', title: 'Bestiary', page_count: 12 })
    render(<FileManagerView />)
    await openMenuOn('bestiary.pdf')

    await userEvent.click(await screen.findByTestId('preview-entry'))

    expect(await screen.findByTestId('preview-page')).toBeInTheDocument()
    expect(filesApi.record).toHaveBeenCalledWith('book', 'rec-1')
  })

  it('renames an item from the context menu', async () => {
    mockFiles.rename.mockResolvedValue({ from: 'books/core', to: 'books/rulebooks', records: 3 })
    render(<FileManagerView />)
    await openMenuOn('core')

    await userEvent.click(screen.getByText('files.rename'))
    const input = await screen.findByLabelText('files.newName')
    await userEvent.clear(input)
    await userEvent.type(input, 'rulebooks')
    await userEvent.click(screen.getByRole('button', { name: 'files.rename' }))

    await waitFor(() => expect(filesApi.rename).toHaveBeenCalledWith('books/core', 'rulebooks'))
    expect(await screen.findByRole('status')).toHaveTextContent('files.renamed')
  })

  it('toggles the NSFW marker on a folder', async () => {
    mockFiles.setMarkers.mockResolvedValue({ path: 'books/core', nsfw: true, container_kind: '' })
    render(<FileManagerView />)
    await openMenuOn('core')

    await userEvent.click(screen.getByText('files.markNsfw'))

    await waitFor(() =>
      expect(filesApi.setMarkers).toHaveBeenCalledWith('books/core', { nsfw: true })
    )
    expect(await screen.findByRole('status')).toHaveTextContent('files.markersUpdated')
  })

  it('sets a container kind from the context menu', async () => {
    mockFiles.setMarkers.mockResolvedValue({ path: 'books/core', container_kind: 'parent' })
    render(<FileManagerView />)
    await openMenuOn('core')

    await openSubmenu('container-submenu')
    await userEvent.click(await screen.findByTestId('kind-parent'))

    await waitFor(() =>
      expect(filesApi.setMarkers).toHaveBeenCalledWith('books/core', { containerKind: 'parent' })
    )
  })

  it('deletes an empty folder from disk after a plain confirmation', async () => {
    mockFiles.folderContents.mockResolvedValue({ has_content: false, name: 'core' })
    mockFiles.deleteEntry.mockResolvedValue({
      path: 'books/core',
      files: 0,
      records: 0,
      files_deleted: true,
    })
    render(<FileManagerView />)
    await openMenuOn('core')

    await userEvent.click(screen.getByTestId('delete-entry'))
    // Nothing to lose, so no typed-name guard stands between here and the delete.
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(screen.queryByTestId('delete-confirm-target')).not.toBeInTheDocument()
    await userEvent.click(screen.getByTestId('delete-files-toggle'))
    await userEvent.click(screen.getByText('files.deletePermanently'))

    await waitFor(() => expect(filesApi.deleteEntry).toHaveBeenCalledWith('books/core', null, true))
    expect(await screen.findByRole('status')).toHaveTextContent('files.folderDeletedCount')
  })

  it('soft-removes a folder and says so, counting records rather than files', async () => {
    // The default path. The flash has to describe what happened, not what was
    // asked for: no file was touched, so "and 0 file(s)" would read as a failure.
    mockFiles.folderContents.mockResolvedValue({ has_content: true, name: 'core' })
    mockFiles.deleteEntry.mockResolvedValue({
      path: 'books/core',
      files: 0,
      records: 3,
      files_deleted: false,
    })
    render(<FileManagerView />)
    await openMenuOn('core')

    await userEvent.click(screen.getByTestId('delete-entry'))
    await userEvent.click(await screen.findByText('files.removeFromLibrary'))

    await waitFor(() =>
      expect(filesApi.deleteEntry).toHaveBeenCalledWith('books/core', null, false)
    )
    expect(await screen.findByRole('status')).toHaveTextContent('files.folderRemovedCount')
  })

  it('makes a folder with content be confirmed by name before deleting', async () => {
    mockFiles.folderContents.mockResolvedValue({ has_content: true, name: 'core' })
    mockFiles.deleteEntry.mockResolvedValue({ path: 'books/core', files: 3, records: 3 })
    render(<FileManagerView />)
    await openMenuOn('core')

    await userEvent.click(screen.getByTestId('delete-entry'))
    await userEvent.click(await screen.findByTestId('delete-files-toggle'))
    const confirm = await screen.findByText('files.deletePermanently')
    // Locked until the name matches — this is the whole guard.
    await waitFor(() => expect(confirm).toBeDisabled())

    await userEvent.type(screen.getByLabelText('files.deleteTypeName'), 'core')
    await waitFor(() => expect(confirm).toBeEnabled())
    await userEvent.click(confirm)

    await waitFor(() =>
      expect(filesApi.deleteEntry).toHaveBeenCalledWith('books/core', 'core', true)
    )
  })

  it('reports why a delete failed', async () => {
    mockFiles.folderContents.mockResolvedValue({ has_content: false, name: 'core' })
    mockFiles.deleteEntry.mockRejectedValue(new Error('Folder is not empty'))
    render(<FileManagerView />)
    await openMenuOn('core')

    await userEvent.click(screen.getByTestId('delete-entry'))
    await userEvent.click(await screen.findByTestId('delete-submit'))

    expect(await screen.findByRole('alert')).toHaveTextContent('Folder is not empty')
  })

  it('offers a destination picker for a file', async () => {
    mockFiles.move.mockResolvedValue({ moved: [{}], skipped: [], count: 1 })
    render(<FileManagerView />)
    await openMenuOn('bestiary.pdf')

    await userEvent.click(screen.getByTestId('move-entry'))
    // The picker lists folders only: a file is never a destination.
    const tree = await screen.findByTestId('move-tree')
    expect(within(tree).queryByText('bestiary.pdf')).not.toBeInTheDocument()

    // The picker browses from the library root, and the mock's root listing
    // stands in for books/ — so the folder offered there is books/core.
    await userEvent.click(within(tree).getByText('core'))
    await userEvent.click(screen.getByText('files.moveHere'))

    await waitFor(() =>
      expect(filesApi.move).toHaveBeenCalledWith(['books/bestiary.pdf'], 'books/core', 'rename')
    )
  })

  it('highlights context-menu rows on hover', async () => {
    render(<FileManagerView />)
    await openMenuOn('core')

    const item = screen.getByText('files.rename')
    fireEvent.mouseEnter(item)
    expect(item.style.background).toBe('var(--bg-card-hover)')
    fireEvent.mouseLeave(item)
    expect(item.style.backgroundColor).toBe('transparent')
  })

  it('offers no folder-only actions for a file', async () => {
    render(<FileManagerView />)
    await openMenuOn('bestiary.pdf')

    // Rename, move and delete apply to files too; marker actions must not.
    expect(screen.getByText('files.rename')).toBeInTheDocument()
    expect(screen.getByTestId('delete-entry')).toBeInTheDocument()
    expect(screen.queryByText('files.markNsfw')).not.toBeInTheDocument()
  })

  it('moves items dropped onto a pane', async () => {
    mockFiles.move.mockResolvedValue({ moved: [{}], skipped: [], count: 1 })
    render(<FileManagerView />)
    const pane = await screen.findByTestId('file-pane-primary')

    // Dropping on the pane background lands in the folder it is anchored to —
    // the gesture for moving something *out* of a subfolder.
    fireEvent.drop(pane, {
      dataTransfer: {
        types: ['application/x-grimoire-paths'],
        getData: () => JSON.stringify({ paths: ['maps/tavern.png'], from: 'maps' }),
      },
    })

    await waitFor(() => expect(filesApi.move).toHaveBeenCalledWith(['maps/tavern.png'], ''))
  })

  it('warns when only some of the selection moved', async () => {
    mockFiles.move.mockResolvedValue({
      moved: [{}],
      skipped: [{ path: 'books/core', reason: 'exists', code: 'conflict' }],
      count: 1,
    })
    render(<FileManagerView />)
    await pinRight()

    const pane = screen.getByTestId('file-pane-primary')
    await userEvent.click(within(pane).getByTestId('entry-bestiary.pdf'))
    await userEvent.click(screen.getByTitle('files.moveAcrossHint'))

    expect(await screen.findByRole('status')).toHaveTextContent('files.movedWithSkips')
  })

  it('moves a selection from the pinned pane back into the primary', async () => {
    mockFiles.move.mockResolvedValue({ moved: [{}], skipped: [], count: 1 })
    render(<FileManagerView />)
    const second = await pinRight()

    await userEvent.click(within(second).getByTestId('entry-bestiary.pdf'))
    const buttons = screen.getAllByTitle('files.moveAcrossHint')
    await userEvent.click(buttons[buttons.length - 1])

    await waitFor(() => expect(filesApi.move).toHaveBeenCalledWith(['books/core/bestiary.pdf'], ''))
  })

  it('refreshes on demand', async () => {
    render(<FileManagerView />)
    await screen.findByTestId('file-pane-primary')
    mockFiles.browse.mockClear()

    await userEvent.click(screen.getByText('files.refresh'))
    await waitFor(() => expect(filesApi.browse).toHaveBeenCalledTimes(1))
  })

  it('refreshes both panes after a successful mutation', async () => {
    mockFiles.move.mockResolvedValue({ moved: [{}], skipped: [], count: 1 })
    render(<FileManagerView />)
    await pinRight()

    const pane = screen.getByTestId('file-pane-primary')
    await userEvent.click(within(pane).getByTestId('entry-bestiary.pdf'))
    mockFiles.browse.mockClear()
    await userEvent.click(screen.getByTitle('files.moveAcrossHint'))

    // Both source and destination change, and either pane may be showing either.
    await waitFor(() => expect(filesApi.browse).toHaveBeenCalledTimes(2))
  })

  it('closes the primary pane and keeps the pinned folder', async () => {
    render(<FileManagerView />)
    await pinRight()

    // Either × is offered, and closing the primary keeps what the user pinned
    // rather than discarding it.
    await userEvent.click(screen.getByTestId('close-pane-primary'))

    expect(screen.getByTestId('split-none')).toBeInTheDocument()
    await waitFor(() => expect(filesApi.browse).toHaveBeenCalledWith('books/core'))
  })

  it('offers a close button on both panes once split', async () => {
    render(<FileManagerView />)
    await pinRight()
    expect(screen.getByTestId('close-pane-primary')).toBeInTheDocument()
    expect(screen.getByTestId('close-pane-secondary')).toBeInTheDocument()
  })

  it('hides a singleton container kind that another folder already claims', async () => {
    mockFiles.browse.mockImplementation((path: string) =>
      Promise.resolve(
        browseResult([folder('core', path)], path, {
          singletons_taken: { 'one-page': 'books/One Page RPGs' },
        })
      )
    )
    render(<FileManagerView />)
    await openMenuOn('core')
    await openSubmenu('container-submenu')

    // Two one-page collections would each claim to be the home of every tiny
    // game, so the taken kind is not offered on a different folder.
    expect(await screen.findByTestId('kind-agnostic')).toBeInTheDocument()
    expect(screen.queryByTestId('kind-one-page')).not.toBeInTheDocument()
  })

  it('lets the holder of a singleton kind change away from it', async () => {
    mockFiles.browse.mockImplementation((path: string) =>
      Promise.resolve(
        browseResult([folder('core', path, { container_kind: 'one-page' })], path, {
          singletons_taken: { 'one-page': 'books/core' },
        })
      )
    )
    render(<FileManagerView />)
    await openMenuOn('core')
    await openSubmenu('container-submenu')

    // Its own kind is omitted (that is not a change), but every other kind —
    // including clearing it — must remain reachable, or the collection could
    // never be moved elsewhere.
    expect(await screen.findByTestId('kind-none')).toBeInTheDocument()
    expect(screen.getByTestId('kind-agnostic')).toBeInTheDocument()
    expect(screen.queryByTestId('kind-one-page')).not.toBeInTheDocument()
  })

  // Which folders can hold category folders is the server's call — a system
  // folder can, a container cannot, however deep the containers nest — so the
  // view keys off the row's flag rather than re-deriving it from the path.
  const showCategoryHost = (host: boolean) =>
    mockFiles.browse.mockImplementation((path: string) => {
      const shown = path || 'books'
      return Promise.resolve(browseResult([folder('core', shown, { category_host: host })], path))
    })

  it('scaffolds category folders for a system folder', async () => {
    showCategoryHost(true)
    mockFiles.scaffold.mockResolvedValue({ path: 'books/core', created: ['Core'], existing: [] })
    render(<FileManagerView />)
    await openMenuOn('core')

    await userEvent.click(await screen.findByTestId('scaffold-categories'))

    await waitFor(() => expect(filesApi.scaffold).toHaveBeenCalledWith('books/core'))
    expect(await screen.findByRole('status')).toHaveTextContent('files.scaffolded')
  })

  it('says when the category folders already existed', async () => {
    showCategoryHost(true)
    mockFiles.scaffold.mockResolvedValue({ path: 'books/core', created: [], existing: ['Core'] })
    render(<FileManagerView />)
    await openMenuOn('core')
    await userEvent.click(await screen.findByTestId('scaffold-categories'))

    expect(await screen.findByRole('status')).toHaveTextContent('files.scaffoldNothingToDo')
  })

  it('hides the category scaffold on a folder that cannot hold categories', async () => {
    // A container holds *systems*, so scaffolding "Core"/"Adventures" onto it
    // would invent systems named after categories. The option is not offered.
    showCategoryHost(false)
    render(<FileManagerView />)
    await openMenuOn('core')

    // The menu is open — the scaffold entry is the only thing missing from it.
    expect(await screen.findByTestId('container-submenu')).toBeInTheDocument()
    expect(screen.queryByTestId('scaffold-categories')).not.toBeInTheDocument()
  })

  it('opens the shared metadata editor for an indexed file', async () => {
    mockFiles.record.mockResolvedValue({ id: 'rec-1', title: 'Bestiary' })
    render(<FileManagerView />)
    await openMenuOn('bestiary.pdf')

    await userEvent.click(await screen.findByTestId('edit-metadata'))

    // The API names collections by folder ("books"); the editor keys by type.
    await waitFor(() => expect(filesApi.record).toHaveBeenCalledWith('book', 'rec-1'))
    expect(await screen.findByTestId('metadata-modal')).toBeInTheDocument()
    expect(screen.getByTestId('metadata-title')).toHaveTextContent('Bestiary')
  })

  it('offers metadata edit on a system folder', async () => {
    // books/<system> folders map to a GameSystem row, which carries editable
    // metadata even though the folder is not an indexed file.
    mockFiles.browse.mockImplementation((path: string) =>
      Promise.resolve(
        browseResult(
          [folder('core', path, { record_id: 'sys-1', collection: 'system', title: 'Core' })],
          path
        )
      )
    )
    mockFiles.record.mockResolvedValue({ id: 'sys-1', title: 'Core' })
    render(<FileManagerView />)
    await openMenuOn('core')

    await userEvent.click(await screen.findByTestId('edit-metadata'))

    await waitFor(() => expect(filesApi.record).toHaveBeenCalledWith('system', 'sys-1'))
    expect(await screen.findByTestId('metadata-modal')).toBeInTheDocument()
  })

  it('offers no metadata edit for a folder with no record', async () => {
    render(<FileManagerView />)
    await openMenuOn('core')
    // An unregistered folder has nothing to edit.
    expect(screen.queryByTestId('edit-metadata')).not.toBeInTheDocument()
  })

  it('refuses to open the editor for a type it cannot render', async () => {
    // The editor looks up its field list by type and threw on a miss, blanking
    // the page. An unknown type must produce a message, not a white screen.
    mockFiles.browse.mockImplementation((path: string) =>
      Promise.resolve(
        browseResult([folder('core', path, { record_id: 'x1', collection: 'campaign' })], path)
      )
    )
    render(<FileManagerView />)
    await openMenuOn('core')
    await userEvent.click(await screen.findByTestId('edit-metadata'))

    expect(await screen.findByRole('status')).toHaveTextContent('files.metadataUnsupported')
    expect(screen.queryByTestId('metadata-modal')).not.toBeInTheDocument()
    expect(filesApi.record).not.toHaveBeenCalled()
  })

  it('reports a record that comes back empty instead of opening a blank editor', async () => {
    mockFiles.record.mockResolvedValue(null)
    render(<FileManagerView />)
    await openMenuOn('bestiary.pdf')
    await userEvent.click(await screen.findByTestId('edit-metadata'))

    expect(await screen.findByRole('status')).toHaveTextContent('files.metadataLoadFailed')
    expect(screen.queryByTestId('metadata-modal')).not.toBeInTheDocument()
  })

  it("omits the folder's current container type from the submenu", async () => {
    mockFiles.browse.mockImplementation((path: string) =>
      Promise.resolve(browseResult([folder('core', path, { container_kind: 'publisher' })], path))
    )
    render(<FileManagerView />)
    await openMenuOn('core')
    await openSubmenu('container-submenu')

    // The submenu lists changes to make; the kind it already has is not one.
    expect(await screen.findByTestId('kind-parent')).toBeInTheDocument()
    expect(screen.queryByTestId('kind-publisher')).not.toBeInTheDocument()
    // "Not a container" stays, since clearing the kind is a real change.
    expect(screen.getByTestId('kind-none')).toBeInTheDocument()
  })

  it('omits "Not a container" for a folder that is not one', async () => {
    render(<FileManagerView />)
    await openMenuOn('core')
    await openSubmenu('container-submenu')

    await screen.findByTestId('kind-parent')
    expect(screen.queryByTestId('kind-none')).not.toBeInTheDocument()
  })

  it('hides the container submenu on a folder that cannot hold systems', async () => {
    // A tokens/ folder. Offering a container type here would write a marker the
    // scanner never reads — the folder would gain a badge and change nothing.
    mockFiles.browse.mockImplementation((path: string) =>
      Promise.resolve(
        browseResult([folder('Goblins', 'tokens', { accepts_container_kind: false })], path)
      )
    )
    render(<FileManagerView />)
    await openMenuOn('Goblins')

    expect(screen.queryByTestId('container-submenu')).not.toBeInTheDocument()
  })

  it('still offers the submenu on a folder already carrying a kind, so it can be cleared', async () => {
    mockFiles.browse.mockImplementation((path: string) =>
      Promise.resolve(
        browseResult(
          [
            folder('Stray', 'tokens', {
              accepts_container_kind: false,
              container_kind: 'publisher',
            }),
          ],
          path
        )
      )
    )
    render(<FileManagerView />)
    await openMenuOn('Stray')
    await openSubmenu('container-submenu')

    expect(await screen.findByTestId('kind-none')).toBeInTheDocument()
  })

  it('marks a tokens folder as a frame folder', async () => {
    mockFiles.browse.mockImplementation((path: string) =>
      Promise.resolve(
        browseResult(
          [
            folder('Fantasy Frames', 'tokens', {
              accepts_container_kind: false,
              accepts_frames_marker: true,
            }),
          ],
          path
        )
      )
    )
    mockFiles.setMarkers.mockResolvedValue({
      path: 'tokens/Fantasy Frames',
      frames_container: true,
    })
    render(<FileManagerView />)
    await openMenuOn('Fantasy Frames')

    await userEvent.click(await screen.findByTestId('toggle-frames'))

    await waitFor(() =>
      expect(filesApi.setMarkers).toHaveBeenCalledWith('tokens/Fantasy Frames', {
        framesContainer: true,
      })
    )
  })

  it('clears the frame marker on a folder that already carries it', async () => {
    mockFiles.browse.mockImplementation((path: string) =>
      Promise.resolve(
        browseResult(
          [
            folder('Fantasy Frames', 'tokens', {
              accepts_frames_marker: true,
              frames_container: true,
            }),
          ],
          path
        )
      )
    )
    mockFiles.setMarkers.mockResolvedValue({ path: 'tokens/Fantasy Frames' })
    render(<FileManagerView />)
    await openMenuOn('Fantasy Frames')

    await userEvent.click(await screen.findByTestId('toggle-frames'))

    await waitFor(() =>
      expect(filesApi.setMarkers).toHaveBeenCalledWith('tokens/Fantasy Frames', {
        framesContainer: false,
      })
    )
  })

  it('offers no frame toggle outside the token library', async () => {
    render(<FileManagerView />)
    await openMenuOn('core')

    expect(screen.queryByTestId('toggle-frames')).not.toBeInTheDocument()
  })

  it('reports a metadata load failure instead of opening an empty editor', async () => {
    mockFiles.record.mockRejectedValue(new Error('Not found'))
    render(<FileManagerView />)
    await openMenuOn('bestiary.pdf')
    await userEvent.click(await screen.findByTestId('edit-metadata'))

    expect(await screen.findByRole('status')).toHaveTextContent('Not found')
    expect(screen.queryByTestId('metadata-modal')).not.toBeInTheDocument()
  })

  it('uploads files dragged in from the desktop', async () => {
    render(<FileManagerView />)
    await openFolderInPane()
    const pane = screen.getByTestId('file-pane-primary')

    const dropped = [new File(['x'], 'new.pdf', { type: 'application/pdf' })]
    fireEvent.drop(pane, {
      dataTransfer: {
        types: ['Files'],
        files: dropped,
        getData: () => '',
      },
    })

    // Files from the desktop are an upload, not a move — the two share the drop
    // target and must not be confused.
    await waitFor(() => expect(uploadQueue.enqueue).toHaveBeenCalled())
    const [entries, destination] = uploadQueue.enqueue.mock.calls[0]
    expect(entries[0].file.name).toBe('new.pdf')
    expect(destination).toBe('books/core')
    expect(filesApi.move).not.toHaveBeenCalled()
  })

  it('ignores a desktop drop on the library root, where an upload cannot land', async () => {
    // Nothing is queued rather than a request being sent to fail: the root is
    // not a folder an upload can target.
    render(<FileManagerView />)
    const pane = await screen.findByTestId('file-pane-primary')
    fireEvent.drop(pane, {
      dataTransfer: {
        types: ['Files'],
        files: [new File(['x'], 'new.pdf', { type: 'application/pdf' })],
        getData: () => '',
      },
    })
    expect(uploadQueue.enqueue).not.toHaveBeenCalled()
  })

  it('queues files chosen from the picker into the right-clicked folder', async () => {
    render(<FileManagerView />)
    await openMenuOn('core')
    await userEvent.click(await screen.findByTestId('upload-files'))

    const input = screen.getByTestId('file-input')
    const file = new File(['x'], 'phb.pdf', { type: 'application/pdf' })
    fireEvent.change(input, { target: { files: [file] } })

    await waitFor(() => expect(uploadQueue.enqueue).toHaveBeenCalled())
    // The destination is the folder the menu was opened on, not an ambiguous
    // "current" folder.
    expect(uploadQueue.enqueue.mock.calls[0][1]).toBe('books/core')
  })

  it("keeps a folder upload's structure", async () => {
    render(<FileManagerView />)
    await openMenuOn('core')
    await userEvent.click(await screen.findByTestId('upload-folder'))

    const file = new File(['x'], 'phb.pdf', { type: 'application/pdf' })
    Object.defineProperty(file, 'webkitRelativePath', { value: 'Core Rules/2024/phb.pdf' })
    fireEvent.change(screen.getByTestId('folder-input'), { target: { files: [file] } })

    await waitFor(() => expect(uploadQueue.enqueue).toHaveBeenCalled())
    expect(uploadQueue.enqueue.mock.calls[0][0][0].relativeDir).toBe('Core Rules/2024')
  })

  it('shows the upload panel once files are queued', async () => {
    render(<FileManagerView />)
    await openMenuOn('core')
    await userEvent.click(await screen.findByTestId('upload-files'))

    uploadQueue.items = [
      { id: 'u1', name: 'a.pdf', size: 1, status: 'uploading', progress: 0.5, error: null },
    ]
    uploadQueue.counts = { queued: 0, uploading: 1, done: 0, error: 0, cancelled: 0 }
    uploadQueue.inFlight = 1

    fireEvent.change(screen.getByTestId('file-input'), {
      target: { files: [new File(['x'], 'a.pdf')] },
    })

    expect(await screen.findByTestId('upload-panel')).toBeInTheDocument()
  })

  it('offers no upload actions on a file', async () => {
    render(<FileManagerView />)
    await openMenuOn('bestiary.pdf')
    // Uploads go *into* a folder; a file is not a destination.
    expect(screen.queryByTestId('upload-files')).not.toBeInTheDocument()
    expect(screen.queryByTestId('upload-folder')).not.toBeInTheDocument()
  })

  it('ignores a picker event that arrived without a destination', async () => {
    render(<FileManagerView />)
    await screen.findByTestId('file-pane-primary')

    // A change event that arrives before the picker set a target has no folder
    // to land in. Guessing one used to mean books/, which quietly put files
    // somewhere the user never chose — so it is dropped instead.
    fireEvent.change(screen.getByTestId('file-input'), {
      target: { files: [new File(['x'], 'stray.pdf')] },
    })

    await waitFor(() => expect(filesApi.browse).toHaveBeenCalled())
    expect(uploadQueue.enqueue).not.toHaveBeenCalled()
  })

  it('starts anchored on the library root, not books/', async () => {
    // The file manager manages maps, tokens and audio too; anchoring on books/
    // hid them behind a "go up" the user had no reason to guess was there.
    render(<FileManagerView />)
    await screen.findByTestId('file-pane-primary')

    await waitFor(() => expect(filesApi.browse).toHaveBeenCalledWith(''))
  })

  // Keyboard shortcuts act on the *focused* pane's cursor. Clicking a row both
  // selects it and puts the cursor on it, which is how these tests position it.
  async function cursorOn(name: string, pane = 'primary') {
    const target = await screen.findByTestId(`file-pane-${pane}`)
    await userEvent.click(within(target).getByTestId(`entry-${name}`))
    return screen.getByTestId(`file-list-${pane === 'primary' ? 'primary' : 'secondary'}`)
  }

  it('previews the row under the cursor on the space bar', async () => {
    mockFiles.record.mockResolvedValue({ id: 'rec-1', title: 'Bestiary', page_count: 12 })
    render(<FileManagerView />)
    const list = await cursorOn('bestiary.pdf')

    fireEvent.keyDown(list, { key: ' ' })

    expect(await screen.findByTestId('preview-page')).toBeInTheDocument()
    expect(filesApi.record).toHaveBeenCalledWith('book', 'rec-1')
  })

  it('refuses to preview a file that was never indexed', async () => {
    // The keyboard reaches rows the context menu hides: it only offers Preview
    // on an indexed file, while Space lands on whatever the cursor is on.
    mockFiles.browse.mockResolvedValue(
      browseResult([file('unindexed.pdf', '', { record_id: null, collection: 'book' })])
    )
    render(<FileManagerView />)
    const list = await cursorOn('unindexed.pdf')

    fireEvent.keyDown(list, { key: ' ' })

    expect(await screen.findByRole('status')).toHaveTextContent('files.previewUnsupported')
    expect(filesApi.record).not.toHaveBeenCalled()
  })

  it('opens the rename dialog on Enter', async () => {
    render(<FileManagerView />)
    const list = await cursorOn('core')

    fireEvent.keyDown(list, { key: 'Enter' })

    expect(await screen.findByLabelText('files.newName')).toHaveValue('core')
  })

  it('opens the delete confirmation on Delete', async () => {
    mockFiles.folderContents.mockResolvedValue({ has_content: false })
    render(<FileManagerView />)
    const list = await cursorOn('bestiary.pdf')

    fireEvent.keyDown(list, { key: 'Delete' })

    expect(await screen.findByRole('dialog')).toBeInTheDocument()
  })

  it('opens the shortcuts overlay from the keyboard and from the toolbar', async () => {
    render(<FileManagerView />)
    const list = await cursorOn('core')

    fireEvent.keyDown(list, { key: '?' })
    expect(await screen.findByText('files.shortcutPreview')).toBeInTheDocument()

    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(screen.queryByText('files.shortcutPreview')).toBeNull())

    // A shortcut is no way to advertise shortcuts, so there is a button too.
    await userEvent.click(screen.getByTestId('shortcuts-button'))
    expect(await screen.findByText('files.shortcutPreview')).toBeInTheDocument()
  })

  // Issue #460: every dialog these shortcuts open used to leave focus on
  // <body> when it closed, so the next keystroke did nothing and the user had
  // to click back into the list — losing their place in a long library.
  it('returns focus to the list when the rename dialog is cancelled', async () => {
    render(<FileManagerView />)
    const list = await cursorOn('core')

    fireEvent.keyDown(list, { key: 'Enter' })
    await screen.findByLabelText('files.newName')
    await userEvent.click(screen.getByRole('button', { name: 'common.cancel' }))

    await waitFor(() => expect(document.activeElement).toBe(list))
  })

  it('returns focus to the list after a rename goes through', async () => {
    mockFiles.rename.mockResolvedValue({ from: 'books/core', to: 'books/rulebooks' })
    render(<FileManagerView />)
    const list = await cursorOn('core')

    fireEvent.keyDown(list, { key: 'Enter' })
    const field = await screen.findByLabelText('files.newName')
    await userEvent.clear(field)
    await userEvent.type(field, 'rulebooks')
    await userEvent.click(screen.getByRole('button', { name: 'files.rename' }))

    await waitFor(() => expect(filesApi.rename).toHaveBeenCalled())
    await waitFor(() => expect(document.activeElement).toBe(list))
  })

  it('leaves the list holding the keys when the preview is closed', async () => {
    // The preview does not move focus into itself — it is dismissed from the
    // `window` and relies on the pane's `[role="dialog"]` guard to stop the
    // arrows reaching the tree behind it. So this pins the end state rather
    // than a hand-back: whatever route the dialog took, the list must be
    // drivable the moment it is gone.
    mockFiles.record.mockResolvedValue({ id: 'rec-1', title: 'Bestiary', page_count: 12 })
    render(<FileManagerView />)
    const list = await cursorOn('bestiary.pdf')

    fireEvent.keyDown(list, { key: ' ' })
    await screen.findByTestId('preview-page')
    // Drop focus first, so passing means the close actually put it back rather
    // than it never having left. (The preview does not steal focus itself, so
    // without this the assertion would hold with no refocus at all.)
    act(() => list.blur())
    expect(document.activeElement).not.toBe(list)
    fireEvent.keyDown(window, { key: 'Escape' })

    await waitFor(() => expect(document.activeElement).toBe(list))
  })

  it('returns focus and keeps a place in the list after a delete', async () => {
    // The sequential-edit case from issue #460: delete a file, and both the
    // keys and the cursor must stay where the work is, not reset to the top.
    mockFiles.folderContents.mockResolvedValue({ has_content: false })
    mockFiles.deleteEntry.mockResolvedValue({
      path: 'books/bestiary.pdf',
      files: 1,
      records: 1,
      files_deleted: true,
    })
    render(<FileManagerView />)
    const list = await cursorOn('bestiary.pdf')

    // Only now does the deleted row leave the listing, so the refresh after the
    // delete reads back a tree without it.
    mockFiles.browse.mockImplementation((path: string) =>
      Promise.resolve(browseResult([folder('core', path || 'books')], path))
    )

    fireEvent.keyDown(list, { key: 'Delete' })
    await screen.findByRole('dialog')
    await userEvent.click(screen.getByTestId('delete-files-toggle'))
    await userEvent.click(screen.getByText('files.deletePermanently'))

    await waitFor(() => expect(filesApi.deleteEntry).toHaveBeenCalled())
    await waitFor(() => expect(document.activeElement).toBe(list))
    // The cursor fell back to the surviving neighbour rather than being dropped,
    // so the next arrow key carries on from there.
    await waitFor(() =>
      expect(list.getAttribute('aria-activedescendant')).toContain(encodeURIComponent('books/core'))
    )
  })

  it('returns focus to the list after the metadata editor saves', async () => {
    // Saving is the usual way out of that dialog, and it closes by its own
    // route rather than through onClose — so it needs the hand-back too.
    mockFiles.record.mockResolvedValue({ id: 'rec-1', title: 'Bestiary' })
    render(<FileManagerView />)
    const list = await cursorOn('bestiary.pdf')

    fireEvent.keyDown(list, { key: 'i', ctrlKey: true })
    await screen.findByTestId('metadata-modal')
    await userEvent.click(screen.getByText('save-metadata'))

    await waitFor(() => expect(screen.queryByTestId('metadata-modal')).toBeNull())
    await waitFor(() => expect(document.activeElement).toBe(list))
  })

  it('returns focus to the pane that opened the dialog when split', async () => {
    // With two panes on screen, guessing wrong sends the next keystroke to the
    // wrong tree — the same class of bug as acting on the wrong file.
    render(<FileManagerView />)
    await pinRight()

    await cursorOn('bestiary.pdf', 'primary')
    const secondList = await cursorOn('core', 'secondary')

    fireEvent.keyDown(secondList, { key: 'Enter' })
    await screen.findByLabelText('files.newName')
    await userEvent.click(screen.getByRole('button', { name: 'common.cancel' }))

    await waitFor(() => expect(document.activeElement).toBe(secondList))
  })

  it('sends keys only to the focused pane when the view is split', async () => {
    // This is what the whole focus-scoped design buys: two panes are on screen,
    // and Enter must rename the row in the one the user is actually in.
    render(<FileManagerView />)
    await pinRight()

    await cursorOn('bestiary.pdf', 'primary')
    const secondList = await cursorOn('core', 'secondary')

    fireEvent.keyDown(secondList, { key: 'Enter' })

    // The secondary pane's cursor row, not the primary's.
    expect(await screen.findByLabelText('files.newName')).toHaveValue('core')
  })
})

// Grimoire reads through a symbolic link and never writes through one (issue
// #978). The menu says so rather than silently offering less.
describe('FileManagerView linked entries', () => {
  const linkedListing = (extra: Fixture = {}) =>
    browseResult([
      folder('Core', 'books', { linked: true, link_target: '/mnt/rpg/core', ...extra }),
      file('rules.pdf', 'books', { linked: true }),
    ])

  async function openMenuOnRow(name: string) {
    const target = await screen.findByTestId('file-pane-primary')
    fireEvent.contextMenu(within(target).getByTestId(`entry-${name}`), {
      clientX: 10,
      clientY: 10,
    })
  }

  it('offers only what reads on a linked folder', async () => {
    mockFiles.browse.mockResolvedValue(linkedListing())
    render(<FileManagerView />)
    await openMenuOnRow('Core')

    expect(screen.getByTestId('download-folder')).toBeInTheDocument()
    for (const id of ['upload-files', 'upload-folder', 'move-entry', 'rename-entry']) {
      expect(screen.queryByTestId(id)).not.toBeInTheDocument()
    }
    expect(screen.queryByText('files.newFolderInside')).not.toBeInTheDocument()
    expect(screen.queryByText('files.markNsfw')).not.toBeInTheDocument()
    expect(screen.queryByTestId('container-submenu')).not.toBeInTheDocument()
    // Removing from the index touches nothing on disk, so it stays.
    expect(screen.getByTestId('delete-entry')).toBeInTheDocument()
    expect(screen.getByTestId('linked-note')).toHaveTextContent('files.linkReadOnly')
    expect(screen.getByTestId('linked-target')).toHaveTextContent('/mnt/rpg/core')
  })

  it('explains a broken link', async () => {
    mockFiles.browse.mockResolvedValue(linkedListing({ broken_link: true }))
    render(<FileManagerView />)
    await openMenuOnRow('Core')

    expect(screen.getByTestId('linked-note')).toHaveTextContent('files.brokenLinkHint')
  })

  it('says a file inside a linked folder is read-only', async () => {
    mockFiles.browse.mockResolvedValue(linkedListing())
    render(<FileManagerView />)
    await openMenuOnRow('rules.pdf')

    expect(screen.queryByTestId('rename-entry')).not.toBeInTheDocument()
    expect(screen.getByTestId('linked-note')).toHaveTextContent('files.linkedReadOnly')
    expect(screen.queryByTestId('linked-target')).not.toBeInTheDocument()
  })

  it('does not open the rename dialog from the keyboard', async () => {
    mockFiles.browse.mockResolvedValue(linkedListing())
    render(<FileManagerView />)
    const target = await screen.findByTestId('file-pane-primary')
    await userEvent.click(within(target).getByTestId('entry-rules.pdf'))

    fireEvent.keyDown(screen.getByTestId('file-list-primary'), { key: 'F2' })

    expect(await screen.findByRole('status')).toHaveTextContent('files.linkedReadOnly')
    expect(screen.queryByLabelText('files.newName')).not.toBeInTheDocument()
  })
})

// Nothing that writes is offered where the mount would refuse it. A mount can
// start at any folder, so each row is judged by itself and the folder holding it.
describe('FileManagerView on a read-only library', () => {
  const WRITES_INSIDE = ['upload-files', 'upload-folder', 'scaffold-categories']
  const CHANGES = ['move-entry', 'rename-entry']

  const listing = (writable: boolean, coreWritable: boolean) =>
    browseResult(
      [
        folder('core', 'books', { writable: coreWritable, category_host: true }),
        file('rules.pdf', 'books'),
      ],
      'books',
      { writable }
    )

  async function openRowMenu(name: string) {
    const pane = await screen.findByTestId('file-pane-primary')
    fireEvent.contextMenu(await within(pane).findByTestId(`entry-${name}`), {
      clientX: 10,
      clientY: 10,
    })
    await screen.findByTestId('delete-entry')
  }

  it('offers only what reads, and removing from the index', async () => {
    mockFiles.browse.mockResolvedValue(listing(false, false))
    render(<FileManagerView />)
    await openRowMenu('core')

    for (const id of [...WRITES_INSIDE, ...CHANGES, 'container-submenu']) {
      expect(screen.queryByTestId(id)).not.toBeInTheDocument()
    }
    expect(screen.queryByText('files.newFolderInside')).not.toBeInTheDocument()
    expect(screen.queryByText('files.markNsfw')).not.toBeInTheDocument()
    expect(screen.getByTestId('download-folder')).toBeInTheDocument()

    await userEvent.click(screen.getByTestId('delete-entry'))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(screen.queryByTestId('delete-files-toggle')).not.toBeInTheDocument()
  })

  it('lets a writable folder be filled but not moved', async () => {
    mockFiles.browse.mockResolvedValue(listing(false, true))
    render(<FileManagerView />)
    await openRowMenu('core')

    for (const id of WRITES_INSIDE) expect(screen.getByTestId(id)).toBeInTheDocument()
    for (const id of CHANGES) expect(screen.queryByTestId(id)).not.toBeInTheDocument()
  })

  it('lets a read-only folder be moved but not filled', async () => {
    mockFiles.browse.mockResolvedValue(listing(true, false))
    render(<FileManagerView />)
    await openRowMenu('core')

    for (const id of WRITES_INSIDE) expect(screen.queryByTestId(id)).not.toBeInTheDocument()
    for (const id of CHANGES) expect(screen.getByTestId(id)).toBeInTheDocument()
    // Its contents could not be erased with it.
    await userEvent.click(screen.getByTestId('delete-entry'))
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(screen.queryByTestId('delete-files-toggle')).not.toBeInTheDocument()
  })

  it('says why a key does not rename, and deletes only from the index', async () => {
    mockFiles.browse.mockResolvedValue(listing(false, false))
    render(<FileManagerView />)
    const pane = await screen.findByTestId('file-pane-primary')
    await userEvent.click(await within(pane).findByTestId('entry-rules.pdf'))
    const list = screen.getByTestId('file-list-primary')

    fireEvent.keyDown(list, { key: 'F2' })
    expect(await screen.findByRole('status')).toHaveTextContent('files.readOnlyHint')
    expect(screen.queryByLabelText('files.newName')).not.toBeInTheDocument()

    fireEvent.keyDown(list, { key: 'Delete' })
    expect(await screen.findByRole('dialog')).toBeInTheDocument()
    expect(screen.queryByTestId('delete-files-toggle')).not.toBeInTheDocument()
  })

  it.each([
    ['the folder it would leave', false, true],
    ['the folder it would go to', true, false],
  ])('does not offer to move across when %s is read-only', async (_label, from, to) => {
    mockFiles.browse.mockImplementation((path: string) =>
      Promise.resolve(
        path === 'books/core'
          ? browseResult([file('inside.pdf', path)], path, { writable: to })
          : listing(from, to)
      )
    )
    render(<FileManagerView />)
    await openRowMenu('core')
    await userEvent.click(screen.getByTestId('pin-submenu'))
    await userEvent.click(await screen.findByTestId('pin-right'))
    const second = await screen.findByTestId('file-pane-secondary')
    await within(second).findByTestId('entry-inside.pdf')

    const row = within(screen.getByTestId('file-pane-primary')).getByTestId('entry-rules.pdf')
    await userEvent.click(row)
    await waitFor(() => expect(row).toHaveAttribute('aria-selected', 'true'))
    expect(screen.queryByTitle('files.moveAcrossHint')).not.toBeInTheDocument()
  })
})
