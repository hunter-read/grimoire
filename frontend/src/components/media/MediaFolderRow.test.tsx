import { describe, it, expect, vi, beforeEach } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import MediaFolderRow from './MediaFolderRow'
import type { MediaFolderRowProps } from './MediaFolderRow'
import { MEDIA_CONFIGS } from './mediaConfig'
import type { MediaItem } from './mediaConfig'

let near = true
vi.mock('../../hooks/useNearViewport', () => ({ default: () => near }))
vi.mock('../../context/AudioPlayerContext', () => ({ useAudioPlayer: () => ({}) }))
vi.mock('../../context/FavoritesContext', () => ({
  useFavorites: () => ({ isFavorite: () => false }),
}))
vi.mock('./VirtualGrid', () => ({
  default: ({ items }: { items: MediaItem[] }) => <div data-testid="grid">{items.length}</div>,
}))
vi.mock('../RescanButton', () => ({ default: () => <button>rescan</button> }))

const onToggle = vi.fn()
const sub = { path: 'Caves', count: 3, items: [], hasMore: false }

const show = (over: Partial<MediaFolderRowProps> = {}) => (
  <MemoryRouter>
    <MediaFolderRow
      config={MEDIA_CONFIGS.map}
      folder="Caves"
      subfolders={{ '': sub, Deep: { ...sub, path: 'Caves/Deep' } }}
      collapsed={new Set(['Caves'])}
      onToggle={onToggle}
      folderTags={{ Caves: ['wet'] }}
      editingFolder={null}
      onSetEditingFolder={() => {}}
      onSaveFolderTags={() => {}}
      bulkMode={false}
      selectedIds={new Set()}
      selectedFolderPaths={new Set()}
      onToggleItem={() => {}}
      onToggleFolder={() => {}}
      folderHref={(p) => `/maps?folder=${p}`}
      anchorId="index-C"
      anchorKey="C"
      {...over}
    />
  </MemoryRouter>
)
const OPEN = new Set<string>()

describe('MediaFolderRow', () => {
  beforeEach(() => {
    near = true
    onToggle.mockClear()
  })

  it('draws a folder in view in full, anchored for the letter rail', () => {
    const { container } = render(show())
    expect(screen.getByRole('link', { name: /open/i })).toBeInTheDocument()
    expect(screen.getByText(/wet/i)).toBeInTheDocument()
    const anchor = container.querySelector<HTMLElement>('[data-index-key="C"]')
    expect(anchor?.id).toBe('index-C')
  })

  it('draws only the heading of a folder far from view', () => {
    near = false
    const { container } = render(show())
    expect(screen.getByRole('heading', { name: /Caves.*6 maps/ })).toBeInTheDocument()
    expect(screen.queryByText(/wet/i)).toBeNull()
    expect(screen.getAllByRole('button')).toHaveLength(1)
    expect(container.querySelector('svg')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Caves' }))
    expect(onToggle).toHaveBeenCalledWith('Caves')
  })

  it('keeps the same heading button, and its focus, as the rest is drawn', () => {
    near = false
    const { rerender } = render(show())
    const button = screen.getByRole('button', { name: 'Caves' })
    button.focus()
    near = true
    rerender(show())
    expect(screen.getByRole('button', { name: 'Caves' })).toBe(button)
    expect(button).toHaveFocus()
  })

  it('loads nothing for an open folder until it is near', () => {
    near = false
    const onLoadFolder = vi.fn()
    render(show({ collapsed: OPEN, onLoadFolder }))
    expect(screen.queryByTestId('grid')).toBeNull()
    expect(screen.queryByTestId('load-more')).toBeNull()
    expect(onLoadFolder).not.toHaveBeenCalled()
  })

  it('keeps an open folder drawn once it has been, until it is closed', () => {
    const { rerender } = render(show({ collapsed: OPEN }))
    near = false
    rerender(show({ collapsed: OPEN }))
    expect(screen.getAllByTestId('grid')).toHaveLength(2)
    rerender(show())
    expect(screen.getAllByRole('button')).toHaveLength(1)
    // Opened again from afar (Expand All): nothing drawn it since.
    rerender(show({ collapsed: OPEN }))
    expect(screen.queryByTestId('grid')).toBeNull()
  })

  it('stays drawn while its tags are being edited', () => {
    const { rerender } = render(show())
    fireEvent.click(screen.getByRole('button', { name: 'Edit' }))
    const box = screen.getByRole('combobox')
    fireEvent.change(box, { target: { value: 'dam' } })
    near = false
    rerender(show())
    expect(screen.getByRole('combobox')).toBe(box)
    expect(box).toHaveValue('dam')
    fireEvent.click(screen.getByRole('button', { name: /done/i }))
    expect(screen.queryByText(/wet/i)).toBeNull()
  })

  it('holds a folder far from view at the measured height', () => {
    near = false
    const { container } = render(show())
    const header = container.querySelector('h2')!.parentElement!.parentElement!
    expect(header.style.minHeight).toContain('--folder-height')
  })
})
