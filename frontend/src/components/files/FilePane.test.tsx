import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, act } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import FilePane, {
  DRAG_MIME,
  edgeScrollStep,
  type FilePaneHandle,
  type FilePaneProps,
} from './FilePane'
import type { PaneRow } from '../../hooks/useLibraryPane'

type Pane = FilePaneProps['pane']

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (k: string, o?: Record<string, unknown>) => (o ? `${k}:${JSON.stringify(o)}` : k),
  }),
}))
vi.mock('../Spinner', () => ({ default: () => <span data-testid="spinner" /> }))

const entryDir = (name: string, extra: Record<string, unknown> = {}) => ({
  name,
  path: `books/System/${name}`,
  is_dir: true,
  child_count: 3,
  nsfw: false,
  container_kind: null,
  ...extra,
})

const entryFile = (name: string, extra: Record<string, unknown> = {}) => ({
  name,
  path: `books/System/${name}`,
  is_dir: false,
  size: 2048,
  record_id: 'r1',
  title: name,
  ...extra,
})

// A stand-in for useLibraryPane(): the state and callbacks the pane reads.
function makePane(overrides: Record<string, unknown> & { rows?: PaneRow[] } = {}): Pane {
  const rows: PaneRow[] = overrides.rows || [
    { entry: entryDir('core'), depth: 0, isOpen: false },
    { entry: entryFile('bestiary.pdf'), depth: 0, isOpen: false },
  ]
  return {
    path: 'books/System',
    rows,
    entries: rows.filter((r) => r.entry).map((r) => r.entry),
    writable: true,
    parent: 'books',
    loading: false,
    error: null,
    selected: new Set(),
    expanded: new Set(),
    folders: {},
    navigate: vi.fn(),
    refresh: vi.fn(),
    toggle: vi.fn(),
    toggleExpand: vi.fn(),
    expand: vi.fn(),
    selectOnly: vi.fn(),
    clearSelection: vi.fn(),
    selectAll: vi.fn(),
    cursor: null,
    cursorTo: vi.fn(),
    isWritable: () => true,
    canChange: () => true,
    ...overrides,
  } as unknown as Pane
}

function renderPane(pane: Pane, props: Partial<FilePaneProps> = {}) {
  const all = {
    onDropPaths: vi.fn(),
    onOpenContext: vi.fn(),
    onRequestCreateFolder: vi.fn(),
    ...props,
  }
  render(
    <FilePane
      pane={pane}
      side="primary"
      {...(all as unknown as Omit<FilePaneProps, 'pane' | 'side'>)}
    />
  )
  return all
}

// jsdom has no DataTransfer, so drag events carry a minimal stand-in.
function dragData(payload: unknown) {
  return {
    types: [DRAG_MIME],
    getData: () => JSON.stringify(payload),
    setData: vi.fn(),
    dropEffect: '',
    effectAllowed: '',
  }
}

// A desktop file drag, which the pane reads as an upload rather than a move.
function fileDragData(files: File[]) {
  return {
    types: ['Files'],
    files,
    getData: () => '',
    setData: vi.fn(),
    dropEffect: '',
    effectAllowed: '',
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(600)
})

describe('FilePane', () => {
  it('creates a folder in the pane\u2019s own folder', async () => {
    // An empty folder has no row to right-click, so the pane needs its own
    // affordance for "make a folder here".
    const onNewFolder = vi.fn()
    renderPane(makePane(), { onNewFolder })

    await userEvent.click(screen.getByTestId('new-folder-primary'))

    expect(onNewFolder).toHaveBeenCalledWith('books/System')
  })

  it('hides the new-folder button on a read-only mount', () => {
    renderPane(makePane({ writable: false }), { onNewFolder: vi.fn() })
    expect(screen.queryByTestId('new-folder-primary')).not.toBeInTheDocument()
  })

  it('omits the new-folder button when no handler is supplied', () => {
    renderPane(makePane())
    expect(screen.queryByTestId('new-folder-primary')).not.toBeInTheDocument()
  })

  it('renders a breadcrumb for the current path', () => {
    renderPane(makePane())
    expect(screen.getByText('files.libraryRoot')).toBeInTheDocument()
    expect(screen.getByText('System')).toBeInTheDocument()
  })

  it('expands a folder from its twisty', async () => {
    const pane = makePane()
    renderPane(pane)
    await userEvent.click(screen.getByTestId('twisty-core'))
    expect(pane.toggleExpand).toHaveBeenCalledWith('books/System/core')
  })

  it('does not select the row when the twisty is used', async () => {
    const pane = makePane()
    renderPane(pane)
    await userEvent.click(screen.getByTestId('twisty-core'))
    // Expanding is a different intent from selecting; the click must not do both.
    expect(pane.selectOnly).not.toHaveBeenCalled()
  })

  it('shows an open twisty and indents children of an expanded folder', () => {
    const pane = makePane({
      rows: [
        { entry: entryDir('core'), depth: 0, isOpen: true },
        { entry: entryFile('phb.pdf'), depth: 1, isOpen: false },
      ],
    })
    renderPane(pane)
    expect(screen.getByTestId('twisty-core')).toHaveAttribute('aria-expanded', 'true')
    expect(screen.getByTestId('entry-phb.pdf').style.paddingLeft).toBe('26px')
  })

  it('files get no twisty, so only folders offer expansion', () => {
    renderPane(makePane())
    expect(screen.queryByTestId('twisty-bestiary.pdf')).not.toBeInTheDocument()
  })

  it('enters the folder on double click', async () => {
    const pane = makePane()
    renderPane(pane)
    await userEvent.dblClick(screen.getByTestId('entry-core'))
    // Double-click drills in, re-anchoring the pane; the twisty is what
    // expands in place. Both intents need a target of their own.
    expect(pane.navigate).toHaveBeenCalledWith('books/System/core')
    expect(pane.toggleExpand).not.toHaveBeenCalled()
  })

  it('does not navigate when a file is double clicked', async () => {
    const pane = makePane()
    renderPane(pane)
    await userEvent.dblClick(screen.getByTestId('entry-bestiary.pdf'))
    expect(pane.navigate).not.toHaveBeenCalled()
  })

  it('selects a single row on click and toggles with a modifier', async () => {
    // Clicking goes through the cursor rather than straight to the selection,
    // so a keyboard range can start from wherever the mouse last landed.
    const pane = makePane()
    renderPane(pane)
    await userEvent.click(screen.getByTestId('entry-bestiary.pdf'))
    expect(pane.cursorTo).toHaveBeenCalledWith('books/System/bestiary.pdf', { extend: false })

    fireEvent.click(screen.getByTestId('entry-core'), { ctrlKey: true })
    expect(pane.toggle).toHaveBeenCalledWith('books/System/core')
    // The modifier click moves the cursor without disturbing the selection it
    // is adding to.
    expect(pane.cursorTo).toHaveBeenCalledWith('books/System/core', { select: false })
  })

  it('extends the selection on a shift-click', () => {
    // Shift-click is range selection, which the pane had no support for at all
    // before the cursor existed to measure a range from.
    const pane = makePane()
    renderPane(pane)
    fireEvent.click(screen.getByTestId('entry-bestiary.pdf'), { shiftKey: true })
    expect(pane.cursorTo).toHaveBeenCalledWith('books/System/bestiary.pdf', { extend: true })
  })

  it('drops onto a folder and moves into that folder', () => {
    const { onDropPaths } = renderPane(makePane())
    fireEvent.drop(screen.getByTestId('entry-core'), {
      dataTransfer: dragData({ paths: ['books/x.pdf'], from: 'books' }),
    })
    expect(onDropPaths).toHaveBeenCalledWith(['books/x.pdf'], 'books/System/core')
  })

  it('drops onto the pane background and moves into the current folder', () => {
    const { onDropPaths } = renderPane(makePane())
    fireEvent.drop(screen.getByTestId('file-pane-primary'), {
      dataTransfer: dragData({ paths: ['books/y.pdf'], from: 'maps' }),
    })
    expect(onDropPaths).toHaveBeenCalledWith(['books/y.pdf'], 'books/System')
  })

  it('uploads a desktop file dropped onto the pane background', () => {
    const { onDropFiles } = renderPane(makePane(), { onDropFiles: vi.fn() })
    const files = [new File(['x'], 'a.pdf')]
    fireEvent.drop(screen.getByTestId('file-pane-primary'), {
      dataTransfer: fileDragData(files),
    })
    expect(onDropFiles).toHaveBeenCalledWith(files, 'books/System')
  })

  it('ignores a desktop file dropped on the library root', () => {
    // There is no folder for it to land in, and the upload API refuses the
    // empty path outright — so the drop is dropped rather than sent to fail.
    const { onDropFiles } = renderPane(makePane({ path: '', parent: null }), {
      onDropFiles: vi.fn(),
    })
    fireEvent.drop(screen.getByTestId('file-pane-primary'), {
      dataTransfer: fileDragData([new File(['x'], 'a.pdf')]),
    })
    expect(onDropFiles).not.toHaveBeenCalled()
  })

  it('still takes a desktop file dropped onto a folder row at the root', () => {
    // The row carries its own path, so this one has somewhere real to go.
    const { onDropFiles } = renderPane(makePane({ path: '', parent: null }), {
      onDropFiles: vi.fn(),
    })
    const files = [new File(['x'], 'a.pdf')]
    fireEvent.drop(screen.getByTestId('entry-core'), { dataTransfer: fileDragData(files) })
    expect(onDropFiles).toHaveBeenCalledWith(files, 'books/System/core')
  })

  it('springs a collapsed folder open when a drag rests on it', () => {
    vi.useFakeTimers()
    const pane = makePane()
    renderPane(pane)

    fireEvent.dragOver(screen.getByTestId('entry-core'), { dataTransfer: dragData({}) })
    expect(pane.expand).not.toHaveBeenCalled()

    act(() => vi.advanceTimersByTime(700))
    // Hovering long enough opens the folder so a drag can continue deeper
    // without being dropped first.
    expect(pane.expand).toHaveBeenCalledWith('books/System/core')
    vi.useRealTimers()
  })

  it('does not spring open when the drag only passes over', () => {
    vi.useFakeTimers()
    const pane = makePane()
    renderPane(pane)
    const row = screen.getByTestId('entry-core')

    fireEvent.dragOver(row, { dataTransfer: dragData({}) })
    act(() => vi.advanceTimersByTime(200))
    fireEvent.dragLeave(row)
    act(() => vi.advanceTimersByTime(700))

    expect(pane.expand).not.toHaveBeenCalled()
    vi.useRealTimers()
  })

  it('clears drag affordances when a drag ends anywhere', () => {
    renderPane(makePane())
    const row = screen.getByTestId('entry-core')
    fireEvent.dragOver(row, { dataTransfer: dragData({}) })

    // A drop handled by the *other* pane never fires this pane's onDrop, so the
    // highlight has to be cleared by the global dragend.
    fireEvent(window, new Event('dragend'))
    expect(row.style.outlineStyle).toBe('none')
  })

  it('ignores a drop carrying no recognisable payload', () => {
    const { onDropPaths } = renderPane(makePane())
    fireEvent.drop(screen.getByTestId('file-pane-primary'), {
      dataTransfer: { types: [DRAG_MIME], getData: () => 'not json' },
    })
    expect(onDropPaths).not.toHaveBeenCalled()
  })

  it('drags the whole selection when the dragged row is part of it', () => {
    const pane = makePane({
      selected: new Set(['books/System/core', 'books/System/bestiary.pdf']),
    })
    renderPane(pane)
    const dt = dragData({})
    fireEvent.dragStart(screen.getByTestId('entry-core'), { dataTransfer: dt })
    expect(JSON.parse(dt.setData.mock.calls[0][1]).paths).toHaveLength(2)
  })

  it('drags only the row when it is not selected', () => {
    renderPane(makePane({ selected: new Set(['books/System/other']) }))
    const dt = dragData({})
    fireEvent.dragStart(screen.getByTestId('entry-core'), { dataTransfer: dt })
    expect(JSON.parse(dt.setData.mock.calls[0][1]).paths).toEqual(['books/System/core'])
  })

  it('marks a read-only folder', () => {
    renderPane(makePane({ writable: false }))
    expect(screen.getByText('files.readOnly')).toBeInTheDocument()
  })

  it('opens the context menu with the entry under the cursor', () => {
    const { onOpenContext } = renderPane(makePane())
    fireEvent.contextMenu(screen.getByTestId('entry-core'), { clientX: 10, clientY: 20 })
    expect(onOpenContext).toHaveBeenCalledWith(
      expect.objectContaining({ entry: expect.objectContaining({ name: 'core' }), side: 'primary' })
    )
  })

  it('opens a row menu on a long press, for touch devices with no right button', () => {
    vi.useFakeTimers()
    try {
      const { onOpenContext } = renderPane(makePane())
      fireEvent.touchStart(screen.getByTestId('entry-core'), {
        touches: [{ clientX: 44, clientY: 88 }],
      })
      act(() => vi.advanceTimersByTime(600))
      expect(onOpenContext).toHaveBeenCalledWith(
        expect.objectContaining({
          entry: expect.objectContaining({ name: 'core' }),
          x: 44,
          y: 88,
        })
      )
    } finally {
      vi.useRealTimers()
    }
  })

  describe('on a touch device', () => {
    const realMatchMedia = globalThis.matchMedia

    // `(pointer: coarse)` is what separates a finger from a mouse; the suite's
    // global stub answers false, so a touch device has to be asked for.
    const asTouch = () => {
      globalThis.matchMedia = (media: string) =>
        ({
          matches: media.includes('coarse'),
          media,
          addEventListener: () => {},
          removeEventListener: () => {},
        }) as unknown as MediaQueryList
    }

    afterEach(() => {
      globalThis.matchMedia = realMatchMedia
    })

    it('gives up the native drag so the hold can open the menu', () => {
      // The bug: with `draggable` set, a touch browser starts its own
      // press-and-hold drag partway through the hold, and the menu never opens.
      asTouch()
      renderPane(makePane())
      const row = screen.getByTestId('entry-core')
      expect(row).not.toHaveAttribute('draggable', 'true')
      // Vertical scrolling stays native, so the tree still scrolls.
      expect(row).toHaveStyle({ touchAction: 'pan-y' })
    })

    it('opens the row menu on a long press', () => {
      asTouch()
      vi.useFakeTimers()
      try {
        const { onOpenContext } = renderPane(makePane())
        fireEvent.touchStart(screen.getByTestId('entry-core'), {
          touches: [{ clientX: 30, clientY: 40 }],
        })
        act(() => vi.advanceTimersByTime(600))
        expect(onOpenContext).toHaveBeenCalledWith(
          expect.objectContaining({ entry: expect.objectContaining({ name: 'core' }) })
        )
      } finally {
        vi.useRealTimers()
      }
    })

    it('keeps the drag on a mouse, where it is the primary gesture', () => {
      renderPane(makePane())
      const row = screen.getByTestId('entry-core')
      expect(row).toHaveAttribute('draggable', 'true')
    })
  })

  describe('the toolbar actions on the pane\u2019s own folder', () => {
    it('offers both upload choices behind one button', async () => {
      const { onPickFiles } = renderPane(makePane(), { onPickFiles: vi.fn() })
      // Closed, the toolbar spends one button on the verb rather than two on
      // its variants.
      expect(screen.queryByTestId('upload-files-primary')).not.toBeInTheDocument()

      await userEvent.click(screen.getByTestId('upload-primary'))
      await userEvent.click(screen.getByTestId('upload-folder-primary'))
      expect(onPickFiles).toHaveBeenCalledWith('books/System', 'folder')
    })

    it('uploads files into the folder the pane is showing', async () => {
      const { onPickFiles } = renderPane(makePane(), { onPickFiles: vi.fn() })
      await userEvent.click(screen.getByTestId('upload-primary'))
      await userEvent.click(screen.getByTestId('upload-files-primary'))
      expect(onPickFiles).toHaveBeenCalledWith('books/System', 'files')
    })

    it('closes the upload menu once a choice is made', async () => {
      renderPane(makePane(), { onPickFiles: vi.fn() })
      await userEvent.click(screen.getByTestId('upload-primary'))
      await userEvent.click(screen.getByTestId('upload-files-primary'))
      expect(screen.queryByTestId('upload-files-primary')).not.toBeInTheDocument()
    })

    it('closes the upload menu on a click elsewhere', async () => {
      renderPane(makePane(), { onPickFiles: vi.fn() })
      await userEvent.click(screen.getByTestId('upload-primary'))
      expect(screen.getByTestId('upload-files-primary')).toBeInTheDocument()
      await userEvent.click(document.body)
      expect(screen.queryByTestId('upload-files-primary')).not.toBeInTheDocument()
    })

    it('scaffolds categories only inside a system folder', async () => {
      const { onScaffold } = renderPane(makePane({ categoryHost: true }), {
        onScaffold: vi.fn(),
      })
      await userEvent.click(screen.getByTestId('scaffold-primary'))
      expect(onScaffold).toHaveBeenCalledWith('books/System')
    })

    it('hides the categories button where categories do not belong', () => {
      // A container holds systems, and so does books/ itself.
      renderPane(makePane({ categoryHost: false }), { onScaffold: vi.fn() })
      expect(screen.queryByTestId('scaffold-primary')).not.toBeInTheDocument()
    })

    it('hides upload and new-folder at the library root', () => {
      // The root holds the collections and nothing else: every write API
      // resolves through `safe_join`, which refuses the empty path the root is
      // represented by. Offering the buttons produced a bare "Path is empty".
      renderPane(makePane({ path: '', parent: null }), {
        onNewFolder: vi.fn(),
        onPickFiles: vi.fn(),
      })
      expect(screen.queryByTestId('upload-primary')).not.toBeInTheDocument()
      expect(screen.queryByTestId('new-folder-primary')).not.toBeInTheDocument()
    })

    it('still offers them one level in, where an upload can land', () => {
      renderPane(makePane({ path: 'books', parent: '' }), {
        onNewFolder: vi.fn(),
        onPickFiles: vi.fn(),
      })
      expect(screen.getByTestId('upload-primary')).toBeInTheDocument()
      expect(screen.getByTestId('new-folder-primary')).toBeInTheDocument()
    })

    it('hides every write action on a read-only mount', () => {
      renderPane(makePane({ writable: false, categoryHost: true }), {
        onNewFolder: vi.fn(),
        onPickFiles: vi.fn(),
        onScaffold: vi.fn(),
      })
      expect(screen.queryByTestId('upload-primary')).not.toBeInTheDocument()
      expect(screen.queryByTestId('scaffold-primary')).not.toBeInTheDocument()
      expect(screen.queryByTestId('new-folder-primary')).not.toBeInTheDocument()
    })
  })

  it('shows badges for container kind, NSFW, and indexed state', () => {
    renderPane(
      makePane({
        rows: [
          {
            entry: entryDir('Publishers', { container_kind: 'publisher', nsfw: true }),
            depth: 0,
            isOpen: false,
          },
        ],
      })
    )
    expect(screen.getByText('files.kind.publisher')).toBeInTheDocument()
    expect(screen.getByText('files.nsfw')).toBeInTheDocument()
  })

  it('badges a folder holding token-editor frames', () => {
    renderPane(
      makePane({
        rows: [
          {
            entry: entryDir('Fantasy Frames', { frames_container: true }),
            depth: 0,
            isOpen: false,
          },
        ],
      })
    )
    expect(screen.getByText('files.framesContainer')).toBeInTheDocument()
  })

  it('badges a frames folder nested under another token folder', () => {
    // tokens/Cyberpunk/Frames is as valid as tokens/Fantasy Frames — the marker
    // is read at whatever depth it sits, with no container chain behind it.
    renderPane(
      makePane({
        rows: [
          {
            entry: {
              ...entryDir('Frames', { frames_container: true }),
              path: 'tokens/Cyberpunk/Frames',
            },
            depth: 1,
            isOpen: false,
          },
        ],
      })
    )
    expect(screen.getByText('files.framesContainer')).toBeInTheDocument()
  })

  it('leaves an ordinary folder unbadged', () => {
    renderPane(makePane({ rows: [{ entry: entryDir('Tokens'), depth: 0, isOpen: false }] }))
    expect(screen.queryByText('files.framesContainer')).not.toBeInTheDocument()
  })

  it('renders placeholder rows for loading, empty, and failed subfolders', () => {
    renderPane(
      makePane({
        rows: [
          { entry: entryDir('core'), depth: 0, isOpen: true },
          { placeholder: 'loading', path: 'books/System/core', depth: 1 },
          { placeholder: 'empty', path: 'books/System/other', depth: 1 },
          { placeholder: 'error', path: 'books/System/bad', depth: 1, text: 'Permission denied' },
        ],
      })
    )
    expect(screen.getByTestId('spinner')).toBeInTheDocument()
    expect(screen.getByText('files.emptyFolder')).toBeInTheDocument()
    expect(screen.getByText('Permission denied')).toBeInTheDocument()
  })

  it('says when a folder is too large to list in full', () => {
    renderPane(
      makePane({
        rows: [
          { entry: entryFile('a.pdf'), depth: 0, isOpen: false },
          { placeholder: 'truncated', path: 'books/System', depth: 0, shown: 2000, total: 48213 },
        ],
      })
    )
    expect(screen.getByText(/files\.truncated/)).toBeInTheDocument()
  })

  it('only mounts a window of rows for a very large tree', () => {
    const rows = Array.from({ length: 20000 }, (_, i) => ({
      entry: entryFile(`file-${i}.pdf`),
      depth: 0,
      isOpen: false,
    }))
    renderPane(makePane({ rows }))
    // Virtualised: the DOM holds a screenful, not the whole library.
    const mounted = screen.getAllByTestId(/^entry-file-/)
    expect(mounted.length).toBeLessThan(80)
    expect(screen.getByTestId('entry-file-0.pdf')).toBeInTheDocument()
  })

  it('points at the right-click action when a folder is empty', () => {
    renderPane(makePane({ rows: [], entries: [] }))
    expect(screen.getByText('files.emptyFolder')).toBeInTheDocument()
    // Folder creation lives in the context menu now, so the empty state points
    // there rather than offering a second, subtly different button.
    expect(screen.getByText('files.emptyFolderHint')).toBeInTheDocument()
  })

  it('offers a close button only when the pane is closable', async () => {
    const onClose = vi.fn()
    renderPane(makePane(), { onClose })
    await userEvent.click(screen.getByTestId('close-pane-primary'))
    expect(onClose).toHaveBeenCalled()
  })

  it('has no close button when it is the only pane', () => {
    renderPane(makePane())
    expect(screen.queryByTestId('close-pane-primary')).not.toBeInTheDocument()
  })
})

describe('edgeScrollStep', () => {
  const box = { top: 100, bottom: 500 }

  it('scrolls up near the top edge', () => {
    // Negative step: a drag held at the top pulls earlier rows into view.
    expect(edgeScrollStep(box, 110)).toBeLessThan(0)
  })

  it('scrolls down near the bottom edge', () => {
    expect(edgeScrollStep(box, 490)).toBeGreaterThan(0)
  })

  it('does nothing in the middle', () => {
    // Otherwise the list would creep while dragging across it.
    expect(edgeScrollStep(box, 300)).toBe(0)
  })

  it('treats the zone boundary as outside', () => {
    expect(edgeScrollStep(box, 100 + 48)).toBe(0)
    expect(edgeScrollStep(box, 500 - 48)).toBe(0)
  })
})

// A deeper tree than the default pane, so parents, children and siblings are all
// reachable: core/ is open with two files under it, adventures/ is closed.
function keyRows() {
  return [
    { entry: entryDir('core'), depth: 0, isOpen: true },
    { entry: entryFile('phb.pdf', { path: 'books/System/core/phb.pdf' }), depth: 1, isOpen: false },
    { entry: entryFile('dmg.pdf', { path: 'books/System/core/dmg.pdf' }), depth: 1, isOpen: false },
    { entry: entryDir('adventures'), depth: 0, isOpen: false },
  ]
}

const press = (key: string, init: Record<string, unknown> = {}) =>
  fireEvent.keyDown(screen.getByTestId('file-list-primary'), { key, ...init })

describe('FilePane keyboard navigation', () => {
  it('moves the cursor down the list', () => {
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core' })
    renderPane(pane)
    press('ArrowDown')
    expect(pane.cursorTo).toHaveBeenCalledWith('books/System/core/phb.pdf', {
      extend: false,
      select: true,
    })
  })

  it('moves the cursor up the list', () => {
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core/dmg.pdf' })
    renderPane(pane)
    press('ArrowUp')
    expect(pane.cursorTo).toHaveBeenCalledWith('books/System/core/phb.pdf', {
      extend: false,
      select: true,
    })
  })

  it('starts at the first row when nothing is under the cursor yet', () => {
    // Arrowing into an untouched pane should land somewhere rather than
    // requiring a click first.
    const pane = makePane({ rows: keyRows() })
    renderPane(pane)
    press('ArrowDown')
    expect(pane.cursorTo).toHaveBeenCalledWith('books/System/core', expect.anything())
  })

  it('stays put when arrowing past either end', () => {
    // Wrapping around a tree of thousands of rows loses the user's place.
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core' })
    renderPane(pane)
    press('ArrowUp')
    expect(pane.cursorTo).not.toHaveBeenCalled()
  })

  it('expands a closed folder with the right arrow', () => {
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/adventures' })
    renderPane(pane)
    press('ArrowRight')
    expect(pane.toggleExpand).toHaveBeenCalledWith('books/System/adventures')
  })

  it('steps into an open folder with the right arrow', () => {
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core' })
    renderPane(pane)
    press('ArrowRight')
    expect(pane.toggleExpand).not.toHaveBeenCalled()
    expect(pane.cursorTo).toHaveBeenCalledWith('books/System/core/phb.pdf', { extend: false })
  })

  it('collapses an open folder with the left arrow, keeping the cursor on it', () => {
    // The cursor moves to the folder *before* it closes: a cursor pointing at a
    // row that just got hidden is dropped, which would lose the user's place.
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core' })
    renderPane(pane)
    press('ArrowLeft')
    expect(pane.cursorTo).toHaveBeenCalledWith('books/System/core')
    expect(pane.toggleExpand).toHaveBeenCalledWith('books/System/core')
  })

  it('steps out to the parent with the left arrow', () => {
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core/dmg.pdf' })
    renderPane(pane)
    press('ArrowLeft')
    expect(pane.cursorTo).toHaveBeenCalledWith('books/System/core', { extend: false })
    expect(pane.toggleExpand).not.toHaveBeenCalled()
  })

  it('jumps to the first and last rows with Home and End', () => {
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core/phb.pdf' })
    renderPane(pane)
    press('End')
    expect(pane.cursorTo).toHaveBeenCalledWith('books/System/adventures', { extend: false })
    press('Home')
    expect(pane.cursorTo).toHaveBeenCalledWith('books/System/core', { extend: false })
  })

  it('extends the selection with shift and an arrow', () => {
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core' })
    renderPane(pane)
    press('ArrowDown', { shiftKey: true })
    expect(pane.cursorTo).toHaveBeenCalledWith('books/System/core/phb.pdf', {
      extend: true,
      select: true,
    })
  })

  it('moves the cursor without selecting when a modifier is held', () => {
    // How a discontiguous selection gets built: move past rows without
    // collapsing the selection onto each one in turn.
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core/phb.pdf' })
    renderPane(pane)
    press('ArrowDown', { metaKey: true })
    expect(pane.cursorTo).toHaveBeenCalledWith('books/System/core/dmg.pdf', {
      extend: false,
      select: false,
    })
  })

  it('opens a folder with the modifier and the down arrow', () => {
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/adventures' })
    renderPane(pane)
    press('ArrowDown', { metaKey: true })
    expect(pane.navigate).toHaveBeenCalledWith('books/System/adventures')
  })

  it('goes to the enclosing folder with the modifier and the up arrow', () => {
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core' })
    renderPane(pane)
    press('ArrowUp', { metaKey: true })
    expect(pane.navigate).toHaveBeenCalledWith('books')
  })

  it('previews the cursor row on the space bar, and never scrolls the pane', () => {
    // Space scrolls by default, which is precisely the surprise this must not
    // cause — so it is swallowed whether or not there is a row to act on.
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core/phb.pdf' })
    const { onPreview } = renderPane(pane, { onPreview: vi.fn() })
    const notScrolled = press(' ')
    expect(onPreview).toHaveBeenCalledWith(
      expect.objectContaining({ path: 'books/System/core/phb.pdf' })
    )
    expect(notScrolled).toBe(false)
  })

  it('renames on Enter and on F2', () => {
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core/phb.pdf' })
    const { onRename } = renderPane(pane, { onRename: vi.fn() })
    press('Enter')
    press('F2')
    expect(onRename).toHaveBeenCalledTimes(2)
  })

  it('opens the delete confirmation on Delete and on Backspace', () => {
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core/phb.pdf' })
    const { onDelete } = renderPane(pane, { onDelete: vi.fn() })
    press('Delete')
    expect(onDelete).toHaveBeenCalledWith(
      expect.objectContaining({ path: 'books/System/core/phb.pdf' })
    )
    // Backspace is historically "browser back" and must never reach it.
    expect(press('Backspace')).toBe(false)
  })

  it('opens the metadata editor on the modifier and I', () => {
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core/phb.pdf' })
    const { onOpenMetadata } = renderPane(pane, { onOpenMetadata: vi.fn() })
    press('i', { metaKey: true })
    expect(onOpenMetadata).toHaveBeenCalled()
  })

  it('selects everything on the modifier and A, without letting the browser do it', () => {
    // Unprevented, the browser selects the page text and buries the row
    // highlight under it.
    const pane = makePane({ rows: keyRows() })
    renderPane(pane)
    expect(press('a', { ctrlKey: true })).toBe(false)
    expect(pane.selectAll).toHaveBeenCalled()
  })

  it('leaves a bare letter alone, so it is not mistaken for a shortcut', () => {
    const pane = makePane({ rows: keyRows() })
    renderPane(pane)
    press('a')
    expect(pane.selectAll).not.toHaveBeenCalled()
  })

  it('clears the selection on Escape', () => {
    const pane = makePane({ rows: keyRows(), selected: new Set(['books/System/core']) })
    renderPane(pane)
    press('Escape')
    expect(pane.clearSelection).toHaveBeenCalled()
  })

  it('lets Escape through when nothing is selected', () => {
    // With nothing active it belongs to whatever else may want it — an open
    // popover, say — rather than being swallowed here.
    const pane = makePane({ rows: keyRows() })
    renderPane(pane)
    press('Escape')
    expect(pane.clearSelection).not.toHaveBeenCalled()
  })

  it('opens the shortcuts overlay on ?', () => {
    const pane = makePane({ rows: keyRows() })
    const { onShowShortcuts } = renderPane(pane, { onShowShortcuts: vi.fn() })
    press('?')
    expect(onShowShortcuts).toHaveBeenCalled()
  })

  it('ignores keys typed into a text field', () => {
    // The rename dialog and the pane share a page; typing "d" into a name must
    // not arrow the tree behind it.
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core' })
    renderPane(pane)
    // Dispatched from a real input inside the list, so the event bubbles up to
    // the handler with the input as its target — which is what happens when a
    // dialog's field sits over the pane.
    const list = screen.getByTestId('file-list-primary')
    const input = document.createElement('input')
    list.appendChild(input)
    fireEvent.keyDown(input, { key: 'ArrowDown' })
    expect(pane.cursorTo).not.toHaveBeenCalled()
  })

  it('goes quiet while a dialog is open', () => {
    // Belt and braces: focus normally moves into a modal, but one that does not
    // trap focus would otherwise let these keys act on the tree behind it.
    const pane = makePane({ rows: keyRows(), cursor: 'books/System/core' })
    renderPane(pane)
    const dialog = document.createElement('div')
    dialog.setAttribute('role', 'dialog')
    document.body.appendChild(dialog)
    press('ArrowDown')
    expect(pane.cursorTo).not.toHaveBeenCalled()
    document.body.removeChild(dialog)
  })

  it('scrolls the cursor row into view when it is below the fold', () => {
    // The list is virtualised, so the target row is usually not mounted and
    // cannot be scrolled to by element — the position is arithmetic instead.
    const rows = Array.from({ length: 100 }, (_, i) => ({
      entry: entryFile(`f${i}.pdf`, { path: `books/System/f${i}.pdf` }),
      depth: 0,
      isOpen: false,
    }))
    renderPane(makePane({ rows, cursor: 'books/System/f90.pdf' }))
    // Row 90 sits at 2700px; a 600px viewport must end just past its bottom.
    expect(screen.getByTestId('file-list-primary').scrollTop).toBe(90 * 30 + 30 - 600)
  })

  it('exposes focus() so a closing dialog can hand the keys back', () => {
    // Issue #460: after a rename or a delete the list must be drivable again
    // without clicking into it.
    const ref: { current: FilePaneHandle | null } = { current: null }
    render(
      <FilePane
        ref={ref}
        pane={makePane({ rows: keyRows() })}
        side="primary"
        {...({} as Omit<FilePaneProps, 'pane' | 'side'>)}
      />
    )

    const list = screen.getByTestId('file-list-primary')
    expect(document.activeElement).not.toBe(list)

    act(() => ref.current!.focus())
    expect(document.activeElement).toBe(list)
  })
})

describe('FilePane unreadable names', () => {
  const lockedRows = () => [
    {
      entry: entryDir('M\ufffdRK BORG', { unreadable_name: true }),
      depth: 0,
      isOpen: false,
    },
    { entry: entryFile('bestiary.pdf'), depth: 0, isOpen: false },
  ]

  it('shows the placeholder name with a help button and no twisty', () => {
    renderPane(makePane({ rows: lockedRows() }))
    const row = screen.getByTestId('entry-M\ufffdRK BORG')
    expect(row).toHaveAttribute('aria-disabled', 'true')
    expect(row).not.toHaveAttribute('draggable')
    expect(screen.queryByTestId('twisty-M\ufffdRK BORG')).toBeNull()
    expect(screen.getByTestId('unreadable-name-help')).toHaveAttribute(
      'aria-label',
      'files.unreadableName'
    )
  })

  it('ignores clicks, double-clicks, and the context menu', () => {
    const pane = makePane({ rows: lockedRows() })
    const props = renderPane(pane)
    const row = screen.getByTestId('entry-M\ufffdRK BORG')
    fireEvent.click(row)
    fireEvent.doubleClick(row)
    fireEvent.contextMenu(row)
    expect(pane.cursorTo).not.toHaveBeenCalled()
    expect(pane.navigate).not.toHaveBeenCalled()
    expect(props.onOpenContext).not.toHaveBeenCalled()
  })

  it('still lets the readable rows beside it work', () => {
    const pane = makePane({ rows: lockedRows() })
    renderPane(pane)
    fireEvent.click(screen.getByTestId('entry-bestiary.pdf'))
    expect(pane.cursorTo).toHaveBeenCalledWith('books/System/bestiary.pdf', { extend: false })
  })
})

// Grimoire reads through a symbolic link and never writes through one (issue
// #978): a linked folder takes no drops and a linked row cannot be dragged.
describe('FilePane linked entries', () => {
  const linkedRows = (extra: Record<string, unknown> = {}): PaneRow[] => [
    {
      entry: entryDir('core', { linked: true, link_target: '/mnt/rpg/core', ...extra }),
      depth: 0,
      isOpen: false,
    },
    { entry: entryFile('bestiary.pdf'), depth: 0, isOpen: false },
  ]

  it('swallows a drop on a linked folder instead of moving into the pane', () => {
    const { onDropPaths } = renderPane(makePane({ rows: linkedRows() }))
    fireEvent.drop(screen.getByTestId('entry-core'), {
      dataTransfer: dragData({ paths: ['books/x.pdf'], from: 'books' }),
    })
    expect(onDropPaths).not.toHaveBeenCalled()
  })

  it('offers no drop target over a linked folder', () => {
    renderPane(makePane({ rows: linkedRows() }))
    const over = new Event('dragover', { bubbles: true, cancelable: true })
    Object.assign(over, { dataTransfer: dragData({ paths: ['books/x.pdf'] }) })
    screen.getByTestId('entry-core').dispatchEvent(over)
    // Not prevented: the browser refuses the drop.
    expect(over.defaultPrevented).toBe(false)
  })

  it('does not drag a linked row', () => {
    renderPane(makePane({ rows: linkedRows() }))
    expect(screen.getByTestId('entry-core').getAttribute('draggable')).toBe('false')
    expect(screen.getByTestId('entry-bestiary.pdf').getAttribute('draggable')).toBe('true')
  })

  it('badges the link and says where it points', () => {
    renderPane(makePane({ rows: linkedRows() }))
    const badge = screen.getByText('files.link')
    expect(badge.getAttribute('title')).toBe('files.linkTarget:{"target":"/mnt/rpg/core"}')
  })

  it('badges a broken link as one', () => {
    renderPane(makePane({ rows: linkedRows({ broken_link: true }) }))
    expect(screen.getByText('files.brokenLink')).toBeInTheDocument()
    expect(screen.queryByText('files.link')).not.toBeInTheDocument()
  })

  it('badges nothing inside a linked folder, only the link itself', () => {
    renderPane(
      makePane({
        rows: [{ entry: entryFile('rules.pdf', { linked: true }), depth: 0, isOpen: false }],
      })
    )
    expect(screen.queryByText('files.link')).not.toBeInTheDocument()
  })

  it('explains a linked folder is read-only for its own reason', () => {
    renderPane(makePane({ writable: false, linked: true }))
    const badge = screen.getByText('files.readOnly').closest('span')!
    expect(badge.getAttribute('title')).toBe('files.linkedReadOnly')
  })

  it('keeps the remount hint for a folder that is simply not writable', () => {
    renderPane(makePane({ writable: false }))
    const badge = screen.getByText('files.readOnly').closest('span')!
    expect(badge.getAttribute('title')).toBe('files.readOnlyHint')
  })
})

// A folder on a read-only mount: nothing in it can be moved, and nothing dropped.
describe('FilePane read-only folders', () => {
  const dragOver = (el: HTMLElement, dataTransfer: Record<string, unknown>) => {
    const over = new Event('dragover', { bubbles: true, cancelable: true })
    Object.assign(over, { dataTransfer })
    act(() => {
      el.dispatchEvent(over)
    })
    return over
  }
  const pdf = () => new File(['x'], 'x.pdf')

  it('does not drag a row out of one', () => {
    renderPane(makePane({ writable: false, canChange: () => false }))
    expect(screen.getByTestId('entry-bestiary.pdf').getAttribute('draggable')).toBe('false')
  })

  it('takes no drop on the pane', () => {
    const onDropFiles = vi.fn()
    const { onDropPaths } = renderPane(makePane({ writable: false }), { onDropFiles })
    const pane = screen.getByTestId('file-pane-primary')

    expect(dragOver(pane, dragData({ paths: ['books/x.pdf'] })).defaultPrevented).toBe(false)
    fireEvent.drop(pane, { dataTransfer: dragData({ paths: ['books/x.pdf'] }) })
    fireEvent.drop(pane, { dataTransfer: fileDragData([pdf()]) })

    expect(onDropPaths).not.toHaveBeenCalled()
    expect(onDropFiles).not.toHaveBeenCalled()
  })

  it('refuses a desktop file outright, so the browser does not open it', () => {
    renderPane(makePane({ writable: false }))
    const data = fileDragData([pdf()])
    const over = dragOver(screen.getByTestId('file-pane-primary'), data)
    expect(over.defaultPrevented).toBe(true)
    expect(data.dropEffect).toBe('none')
  })

  it('takes no drop on a read-only folder in a writable one, but opens it', () => {
    vi.useFakeTimers()
    try {
      const pane = makePane({
        rows: [{ entry: entryDir('core', { writable: false }), depth: 0, isOpen: false }],
      })
      const { onDropPaths } = renderPane(pane)
      const row = screen.getByTestId('entry-core')

      const over = dragOver(row, dragData({ paths: ['books/x.pdf'] }))
      expect(over.defaultPrevented).toBe(false)
      act(() => {
        vi.advanceTimersByTime(1000)
      })
      expect(pane.expand).toHaveBeenCalledWith('books/System/core')

      fireEvent.drop(row, { dataTransfer: dragData({ paths: ['books/x.pdf'] }) })
      expect(onDropPaths).not.toHaveBeenCalled()
    } finally {
      vi.useRealTimers()
    }
  })

  it('stops marking the last folder as the target once over a read-only one', () => {
    renderPane(
      makePane({
        rows: [
          { entry: entryDir('open', { writable: true }), depth: 0, isOpen: true },
          { entry: entryDir('core', { writable: false }), depth: 0, isOpen: true },
        ],
      })
    )
    const open = screen.getByTestId('entry-open')
    dragOver(open, dragData({ paths: ['books/x.pdf'] }))
    expect(open.style.outline).toContain('dashed')
    dragOver(screen.getByTestId('entry-core'), dragData({ paths: ['books/x.pdf'] }))
    expect(open.style.outline).not.toContain('dashed')
  })

  it('takes a drop on a writable folder in a read-only one', () => {
    const { onDropPaths } = renderPane(
      makePane({
        writable: false,
        rows: [{ entry: entryDir('core', { writable: true }), depth: 0, isOpen: false }],
      })
    )
    fireEvent.drop(screen.getByTestId('entry-core'), {
      dataTransfer: dragData({ paths: ['books/x.pdf'] }),
    })
    expect(onDropPaths).toHaveBeenCalledWith(['books/x.pdf'], 'books/System/core')
  })
})
