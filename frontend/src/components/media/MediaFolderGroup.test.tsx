import { describe, it, expect, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import userEvent from '@testing-library/user-event'
import RealMediaFolderGroup from './MediaFolderGroup'
import type { ReactNode } from 'react'
import type { MediaFolderGroupProps } from './MediaFolderGroup'
import { MEDIA_CONFIGS } from './mediaConfig'
import type { MediaItem } from './mediaConfig'
import type { AudioTrack } from '../../context/AudioPlayerContext'

const playQueue = vi.fn()
vi.mock('../../context/AudioPlayerContext', () => ({
  useAudioPlayer: () => ({ playQueue }),
}))
vi.mock('../../api', () => ({ mediaUrl: (p: string) => `http://localhost${p}` }))
vi.mock('./MediaCard', () => ({
  default: ({ item }: { item: MediaItem }) => <div>{item.filename}</div>,
}))
vi.mock('./VirtualGrid', () => ({
  default: ({
    items,
    renderItem,
  }: {
    items: MediaItem[]
    renderItem: (item: MediaItem) => ReactNode
  }) => <div>{items.map(renderItem)}</div>,
}))
vi.mock('../RescanButton', () => ({
  default: ({ scope }: { scope: string }) => <span data-testid="rescan" data-scope={scope} />,
}))
// Real-ish FolderTagRow: exposes its edit + save affordances so the editing
// branches of the folder group are exercised.
vi.mock('./FolderTagRow', () => ({
  default: ({
    editing,
    onEdit,
    onSave,
    onCancel,
  }: {
    editing: boolean
    onEdit: () => void
    onSave: (tags: string[]) => void
    onCancel: () => void
  }) =>
    editing ? (
      <span>
        <button data-testid="save-folder-tags" onClick={() => onSave(['t'])}>
          save
        </button>
        <button data-testid="cancel-folder-tags" onClick={onCancel}>
          cancel
        </button>
      </span>
    ) : (
      <button data-testid="edit-folder-tags" onClick={onEdit}>
        edit
      </button>
    ),
}))

// A folder group now carries server counts and lazily loaded items per folder
// (issue #221). These tests describe a folder by its items, so this adapts that
// to the new shape: every folder fully loaded, and whole-folder fetches (Play)
// answered from the same items.
function MediaFolderGroup({
  folder,
  subfolders,
  ...rest
}: Omit<MediaFolderGroupProps, 'subfolders'> & {
  subfolders: Record<string, Partial<MediaItem>[]>
}) {
  const groups = Object.fromEntries(
    Object.entries(subfolders).map(([sub, items]) => [
      sub,
      {
        path: sub ? `${folder}/${sub}` : folder,
        count: items.length,
        items: items as MediaItem[],
        hasMore: false,
      },
    ])
  )
  const byPath = Object.fromEntries(Object.values(groups).map((g) => [g.path, g.items]))
  return (
    <RealMediaFolderGroup
      folder={folder}
      subfolders={groups}
      onFetchFolderItems={async (paths: string[]) => paths.flatMap((p) => byPath[p] || [])}
      {...rest}
    />
  )
}

const baseProps = (over: Partial<Omit<MediaFolderGroupProps, 'subfolders'>> = {}) => ({
  collapsed: new Set<string>(),
  onToggle: vi.fn(),
  folderTags: {},
  editingFolder: null,
  onSetEditingFolder: vi.fn(),
  onSaveFolderTags: vi.fn(),
  onSelectItem: vi.fn(),
  bulkMode: false,
  selectedIds: new Set<string>(),
  selectedFolderPaths: new Set<string>(),
  onToggleItem: vi.fn(),
  onToggleFolder: vi.fn(),
  onDownload: vi.fn(),
  ...over,
})

const audioItems = [
  { id: 'a1', filename: 't1.mp3', title: 'One', has_artwork: false, is_missing: false },
  { id: 'a2', filename: 't2.mp3', title: 'Two', has_artwork: true, is_missing: false },
  { id: 'a3', filename: 'missing.mp3', title: 'Gone', is_missing: true },
]

describe('MediaFolderGroup — audio', () => {
  it('shows a Play button that queues non-missing tracks', async () => {
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.audio}
        folder="Ambient"
        subfolders={{ '': audioItems }}
        {...baseProps()}
      />
    )
    const playBtn = screen.getByTitle(/play ambient/i)
    await userEvent.click(playBtn)
    expect(playQueue).toHaveBeenCalledTimes(1)
    const queued = playQueue.mock.calls[0][0]
    // The missing track is excluded.
    expect(queued.map((t: AudioTrack) => t.id)).toEqual(['a1', 'a2'])
  })

  it('says so when the folder cannot be fetched to play', async () => {
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.audio}
        folder="Ambient"
        subfolders={{ '': audioItems }}
        {...baseProps()}
        onFetchFolderItems={() => Promise.reject(new Error('Could not list the folder'))}
      />
    )
    await userEvent.click(screen.getByTitle(/play ambient/i))
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not list the folder')
    expect(playQueue).not.toHaveBeenCalled()
  })

  it('does not show a Play button for a non-audio gallery (maps)', () => {
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.map}
        folder="Dungeons"
        subfolders={{ '': [{ id: 'm1', filename: 'm.png' }] }}
        {...baseProps()}
      />
    )
    expect(screen.queryByTitle(/^play /i)).not.toBeInTheDocument()
  })

  it('renders named subfolders and their items', () => {
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.map}
        folder="Dungeons"
        subfolders={{
          '': [{ id: 'm1', filename: 'root.png' }],
          caves: [{ id: 'm2', filename: 'cave.png' }],
        }}
        {...baseProps()}
      />
    )
    expect(screen.getByText('root.png')).toBeInTheDocument()
    expect(screen.getByText('cave.png')).toBeInTheDocument()
    // The subfolder name is shown (title-cased).
    expect(screen.getByText(/caves/i)).toBeInTheDocument()
  })

  it('fires onDownload when the folder download button is clicked', async () => {
    const onDownload = vi.fn()
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.map}
        folder="Dungeons"
        subfolders={{ '': [{ id: 'm1', filename: 'm.png' }] }}
        {...baseProps({ onDownload })}
      />
    )
    await userEvent.click(screen.getByTitle(/download all maps/i))
    expect(onDownload).toHaveBeenCalled()
  })

  it('collapses when the header toggle is clicked', async () => {
    const onToggle = vi.fn()
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.map}
        folder="Dungeons"
        subfolders={{ '': [{ id: 'm1', filename: 'm.png' }] }}
        {...baseProps({ onToggle })}
      />
    )
    await userEvent.click(screen.getByRole('button', { name: /^dungeons/i, expanded: true }))
    expect(onToggle).toHaveBeenCalledWith('Dungeons')
  })

  it('renders in bulk mode without the download/play controls', () => {
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.audio}
        folder="Ambient"
        subfolders={{ '': [{ id: 'a1', filename: 't.mp3', is_missing: false }] }}
        {...baseProps({ bulkMode: true })}
      />
    )
    // In bulk mode the folder download + play buttons are hidden.
    expect(screen.queryByTitle(/^play /i)).not.toBeInTheDocument()
    expect(screen.queryByTitle(/download all/i)).not.toBeInTheDocument()
    // The folder name still renders.
    expect(screen.getByText(/ambient/i)).toBeInTheDocument()
  })

  it('downloads a named subfolder via its download button', async () => {
    const onDownload = vi.fn()
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.map}
        folder="Dungeons"
        subfolders={{ caves: [{ id: 'm2', filename: 'cave.png' }] }}
        {...baseProps({ onDownload })}
      />
    )
    await userEvent.click(screen.getByTitle(/download maps in caves/i))
    expect(onDownload).toHaveBeenCalledWith(
      expect.objectContaining({ params: expect.objectContaining({ folder: 'Dungeons/caves' }) })
    )
  })

  it('collapses a subfolder when its toggle is clicked', async () => {
    const onToggle = vi.fn()
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.map}
        folder="Dungeons"
        subfolders={{ caves: [{ id: 'm2', filename: 'cave.png' }] }}
        {...baseProps({ onToggle })}
      />
    )
    await userEvent.click(screen.getByRole('button', { name: /^caves/i, expanded: true }))
    expect(onToggle).toHaveBeenCalledWith('Dungeons::caves')
  })

  it('edits root folder tags', async () => {
    const onSaveFolderTags = vi.fn()
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.map}
        folder="Dungeons"
        subfolders={{ '': [{ id: 'm1', filename: 'm.png' }] }}
        {...baseProps({ onSaveFolderTags })}
      />
    )
    await userEvent.click(screen.getAllByTestId('edit-folder-tags')[0])
    await userEvent.click(screen.getByTestId('save-folder-tags'))
    expect(onSaveFolderTags).toHaveBeenCalledWith('Dungeons', ['t'])
  })

  it('starts editing a subfolder tag row', async () => {
    const onSetEditingFolder = vi.fn()
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.map}
        folder="Dungeons"
        subfolders={{ caves: [{ id: 'm2', filename: 'cave.png' }] }}
        {...baseProps({ onSetEditingFolder })}
      />
    )
    // Click the subfolder's (non-editing) tag-row edit affordance.
    const edits = screen.getAllByTestId('edit-folder-tags')
    await userEvent.click(edits[edits.length - 1])
    expect(onSetEditingFolder).toHaveBeenCalledWith('Dungeons::caves')
  })

  it('saves and cancels a subfolder tag edit via editingFolder', async () => {
    const onSaveFolderTags = vi.fn()
    const onSetEditingFolder = vi.fn()
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.map}
        folder="Dungeons"
        subfolders={{ caves: [{ id: 'm2', filename: 'cave.png' }] }}
        {...baseProps({
          editingFolder: 'Dungeons::caves',
          onSaveFolderTags,
          onSetEditingFolder,
        })}
      />
    )
    await userEvent.click(screen.getByTestId('save-folder-tags'))
    expect(onSaveFolderTags).toHaveBeenCalledWith('Dungeons/caves', ['t'])
    await userEvent.click(screen.getByTestId('cancel-folder-tags'))
    expect(onSetEditingFolder).toHaveBeenCalledWith(null)
  })

  it('plays an audio folder including its subfolder tracks', async () => {
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.audio}
        folder="Ambient"
        subfolders={{
          '': [{ id: 'a1', filename: 't1.mp3', is_missing: false }],
          battle: [{ id: 'a2', filename: 't2.mp3', is_missing: false }],
        }}
        {...baseProps()}
      />
    )
    await userEvent.click(screen.getByTitle(/play ambient/i))
    const queued = playQueue.mock.calls[0][0].map((t: AudioTrack) => t.id)
    expect(queued).toEqual(['a1', 'a2'])
  })

  it('shows a per-subfolder Play button that queues only that subfolder', async () => {
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.audio}
        folder="Ambient"
        subfolders={{
          '': [{ id: 'a1', filename: 't1.mp3', is_missing: false }],
          battle: [
            { id: 'a2', filename: 't2.mp3', is_missing: false },
            { id: 'a3', filename: 'gone.mp3', is_missing: true },
          ],
        }}
        {...baseProps()}
      />
    )
    await userEvent.click(screen.getByTitle(/play battle/i))
    // Only the subfolder's non-missing tracks are queued.
    expect(playQueue).toHaveBeenLastCalledWith([expect.objectContaining({ id: 'a2' })])
  })
})

describe('MediaFolderGroup — screen readers', () => {
  it('makes the folder and its subfolders headings, one level apart', () => {
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.map}
        folder="Dungeons"
        subfolders={{ caves: [{ id: 'm2', filename: 'cave.png' }] }}
        {...baseProps()}
      />
    )
    // The count reads with the folder name.
    expect(screen.getByRole('heading', { level: 2 })).toHaveTextContent(/Dungeons.*1 map/)
    expect(screen.getByRole('heading', { level: 3 })).toHaveTextContent(/Caves/)
  })

  it('names each download and play button after its folder', () => {
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.audio}
        folder="Ambient"
        subfolders={{ rain: audioItems }}
        {...baseProps()}
      />
    )
    expect(screen.getByRole('button', { name: /download all audio in ambient/i })).toBeVisible()
    expect(screen.getByRole('button', { name: /download audio in rain/i })).toBeVisible()
    expect(screen.getByRole('button', { name: /play rain/i })).toBeVisible()
  })
})

describe('MediaFolderGroup — frame folders', () => {
  const tokenItems = [{ id: 't1', filename: 'ring.png', is_missing: false }]

  it('badges a top-level folder holding editor frames', () => {
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.token}
        folder="Fantasy Frames"
        subfolders={{ '': tokenItems }}
        {...baseProps({ frameFolders: new Set(['Fantasy Frames']) })}
      />
    )
    expect(screen.getByText('Frames')).toBeInTheDocument()
  })

  it('badges a nested frame folder, matched on its full path', () => {
    // tokens/Cyberpunk/Overlays is as valid as a top-level frame folder, so the
    // match has to be on the joined path rather than the leaf name. The subfolder
    // is named something other than "Frames" so the badge cannot be confused
    // with the folder's own heading.
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.token}
        folder="Cyberpunk"
        subfolders={{ Overlays: tokenItems }}
        {...baseProps({ frameFolders: new Set(['Cyberpunk/Overlays']) })}
      />
    )
    expect(screen.getByText('Frames')).toBeInTheDocument()
  })

  it('leaves an ordinary token folder unbadged', () => {
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.token}
        folder="Goblins"
        subfolders={{ '': tokenItems }}
        {...baseProps({ frameFolders: new Set(['Fantasy Frames']) })}
      />
    )
    expect(screen.queryByText('Frames')).not.toBeInTheDocument()
  })

  it('does not badge a parent just because a child is a frame folder', () => {
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.token}
        folder="Cyberpunk"
        subfolders={{ '': tokenItems }}
        {...baseProps({ frameFolders: new Set(['Cyberpunk/Frames']) })}
      />
    )
    expect(screen.queryByText('Frames')).not.toBeInTheDocument()
  })

  it('survives a collection that is never given a frame-folder set', () => {
    // Maps, audio and the rest have no such concept and pass nothing.
    render(
      <MediaFolderGroup
        config={MEDIA_CONFIGS.map}
        folder="Dungeons"
        subfolders={{ '': tokenItems }}
        {...baseProps()}
      />
    )
    expect(screen.queryByText('Frames')).not.toBeInTheDocument()
  })
})

describe('MediaFolderGroup — paged folders (issue #221)', () => {
  it('shows the server count and asks for the next page of an open folder', async () => {
    const onLoadFolder = vi.fn()
    render(
      <RealMediaFolderGroup
        config={MEDIA_CONFIGS.map}
        folder="Caves"
        subfolders={{
          '': {
            path: 'Caves',
            count: 40,
            items: [{ id: 'm1', filename: 'm.png' } as MediaItem],
            hasMore: true,
          },
        }}
        onLoadFolder={onLoadFolder}
        {...baseProps()}
      />
    )
    expect(screen.getByText('m.png')).toBeInTheDocument()
    // The header counts the whole folder, not the page that has loaded.
    expect(screen.getByText(/40/)).toBeInTheDocument()
    // The sentinel is on screen in a layout-less test, so the next page is asked for.
    await vi.waitFor(() => expect(onLoadFolder).toHaveBeenCalledWith('Caves'))
  })

  it('shows a spinner while a page loads, and asks for nothing more', async () => {
    const onLoadFolder = vi.fn()
    render(
      <RealMediaFolderGroup
        config={MEDIA_CONFIGS.map}
        folder="Caves"
        subfolders={{ '': { path: 'Caves', count: 3, items: [], hasMore: true, loading: true } }}
        onLoadFolder={onLoadFolder}
        {...baseProps()}
      />
    )
    expect(document.querySelector('svg')).toBeInTheDocument()
    await new Promise((r) => setTimeout(r, 0))
    expect(onLoadFolder).not.toHaveBeenCalled()
  })

  it('plays a whole folder, fetched in full rather than the loaded page', async () => {
    playQueue.mockClear()
    const onFetchFolderItems = vi.fn(async () => audioItems as MediaItem[])
    render(
      <RealMediaFolderGroup
        config={MEDIA_CONFIGS.audio}
        folder="Ambient"
        subfolders={{
          '': { path: 'Ambient', count: 3, items: [], hasMore: true },
          Rain: { path: 'Ambient/Rain', count: 2, items: [], hasMore: true },
        }}
        onFetchFolderItems={onFetchFolderItems}
        {...baseProps({ collapsed: new Set(['Ambient']) })}
      />
    )
    await userEvent.click(screen.getByTitle(/play ambient/i))
    expect(onFetchFolderItems).toHaveBeenCalledWith(['Ambient', 'Ambient/Rain'])
    expect(playQueue.mock.calls.at(-1)![0].map((t: AudioTrack) => t.id)).toEqual(['a1', 'a2'])
  })
})

describe('MediaFolderGroup - opening and pinning folders', () => {
  const mapItems = [{ id: 'm1', filename: 'lava.png' }]

  it('links the folder and each subfolder to their own page', () => {
    render(
      <MemoryRouter>
        <MediaFolderGroup
          {...baseProps()}
          config={MEDIA_CONFIGS.map}
          folder="Tom Cartos/Caverns"
          label="Caverns"
          subfolders={{ '': mapItems, Lava: mapItems }}
          folderHref={(path) => `/maps?folder=${encodeURIComponent(path)}`}
        />
      </MemoryRouter>
    )
    expect(screen.getByRole('heading', { level: 2, name: /Caverns/ })).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open Caverns' })).toHaveAttribute(
      'href',
      '/maps?folder=Tom%20Cartos%2FCaverns'
    )
    expect(screen.getByRole('link', { name: 'Open Lava' })).toHaveAttribute(
      'href',
      '/maps?folder=Tom%20Cartos%2FCaverns%2FLava'
    )
    expect(screen.getByRole('button', { name: 'Download all maps in Caverns' })).toBeInTheDocument()
  })

  it('sits one level down under a letter heading', () => {
    render(
      <MemoryRouter>
        <MediaFolderGroup
          {...baseProps()}
          config={MEDIA_CONFIGS.map}
          folder="Caverns"
          subfolders={{ Lava: mapItems }}
          headingLevel={3}
        />
      </MemoryRouter>
    )
    expect(screen.getByRole('heading', { level: 3, name: /Caverns/ })).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 4, name: /Lava/ })).toBeInTheDocument()
  })

  it('pins and unpins the folder', () => {
    const onTogglePin = vi.fn()
    render(
      <MemoryRouter>
        <MediaFolderGroup
          {...baseProps()}
          config={MEDIA_CONFIGS.map}
          folder="Czepeku"
          subfolders={{ '': mapItems }}
          isPinned={(path) => path === 'Czepeku'}
          onTogglePin={onTogglePin}
        />
      </MemoryRouter>
    )
    const pin = screen.getByRole('button', { name: 'Pin Czepeku' })
    expect(pin).toHaveAttribute('aria-pressed', 'true')
    fireEvent.click(pin)
    expect(onTogglePin).toHaveBeenCalledWith('Czepeku')
  })

  it('offers neither for the collection root', () => {
    render(
      <MemoryRouter>
        <MediaFolderGroup
          {...baseProps()}
          config={MEDIA_CONFIGS.map}
          folder="(Root)"
          subfolders={{ '': mapItems }}
          folderHref={() => '/x'}
          onTogglePin={vi.fn()}
        />
      </MemoryRouter>
    )
    expect(screen.queryByRole('link', { name: /^Open/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Pin/ })).not.toBeInTheDocument()
  })
})

describe('MediaFolderGroup - book shelf folders (issue #1008)', () => {
  const scopes = () => screen.getAllByTestId('rescan').map((el) => el.getAttribute('data-scope'))

  it('badges a folder read from books/ and rescans it where it lives', () => {
    render(
      <MemoryRouter>
        <MediaFolderGroup
          config={MEDIA_CONFIGS.map}
          folder="books"
          subfolders={{ 'D&D 5e/Maps': [{ id: 'm1', filename: 'cave.png' }] }}
          {...baseProps({ canTag: true })}
        />
      </MemoryRouter>
    )
    expect(screen.getByText('In books')).toBeInTheDocument()
    expect(scopes()).toEqual(['books', 'books/D&D 5e/Maps'])
  })

  it("leaves the gallery's own folders unbadged, rescanned under the collection", () => {
    render(
      <MemoryRouter>
        <MediaFolderGroup
          config={MEDIA_CONFIGS.map}
          folder="Swamps"
          subfolders={{ Bog: [{ id: 'm2', filename: 'fen.png' }] }}
          {...baseProps({ canTag: true })}
        />
      </MemoryRouter>
    )
    expect(screen.queryByText('In books')).toBeNull()
    expect(scopes()).toEqual(['maps/Swamps', 'maps/Swamps/Bog'])
  })
})
