import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import type { SystemBulkActions } from '../../hooks/useSystemBulkActions'
import SystemShelfOverlays from './SystemShelfOverlays'

vi.mock('../DownloadArchiveModal', () => ({
  default: ({ title, onClose }: { title: string; onClose: () => void }) => (
    <div data-testid="download-modal">
      {title}
      <button onClick={onClose}>close-download</button>
    </div>
  ),
}))

vi.mock('../BulkActionBar', () => ({
  default: (props: {
    count: number
    onAddToCampaign: () => void
    onBulkEdit: () => void
    onDone: () => void
    onApplyTags: (tags: string[]) => void
  }) => (
    <div data-testid="bulk-bar">
      <span data-testid="bulk-count">{props.count}</span>
      <button onClick={props.onAddToCampaign}>add-to-campaign</button>
      <button onClick={props.onBulkEdit}>bulk-edit</button>
      <button onClick={props.onDone}>done</button>
      <button onClick={() => props.onApplyTags(['x'])}>apply-tags</button>
    </div>
  ),
}))

vi.mock('../AddToCampaignModal', () => ({
  default: ({
    items,
    onClose,
    onAdded,
  }: {
    items: { resource_type: string; resource_id: string }[]
    onClose: () => void
    onAdded: () => void
  }) => (
    <div data-testid="add-to-campaign">
      {items.map((i) => `${i.resource_type}:${i.resource_id}`).join(',')}
      <button onClick={onClose}>close-campaign</button>
      <button onClick={onAdded}>added-campaign</button>
    </div>
  ),
}))

vi.mock('../BulkEditModal', () => ({
  default: ({
    items,
    onClose,
    onSaved,
  }: {
    items: { id: string }[]
    onClose: () => void
    onSaved: (edited: Record<string, unknown>) => void
  }) => (
    <div data-testid="bulk-edit-modal">
      {items.length}
      <button onClick={onClose}>close-edit</button>
      <button onClick={() => onSaved({ b1: { year: 1999 } })}>save-edit</button>
    </div>
  ),
}))

const makeActions = (overrides: Partial<SystemBulkActions> = {}): SystemBulkActions =>
  ({
    bulk: { exit: vi.fn() },
    bulkMode: false,
    selectedBookIds: new Set(),
    totalSelected: 0,
    bulkApplying: false,
    showAddToCampaign: false,
    setShowAddToCampaign: vi.fn(),
    showBulkEdit: false,
    setShowBulkEdit: vi.fn(),
    merge: { barProps: {}, dialog: null },
    selectedBookObjects: () => [{ id: 'b1' }],
    applyBulkTags: vi.fn(),
    applyBookEdits: vi.fn(),
    ...overrides,
  }) as unknown as SystemBulkActions

const renderOverlays = (
  actions: SystemBulkActions,
  downloadModal: { title: string; params: Record<string, string> } | null = null,
  onCloseDownload = vi.fn()
) =>
  render(
    <SystemShelfOverlays
      downloadModal={downloadModal}
      onCloseDownload={onCloseDownload}
      actions={actions}
      existingCategories={[]}
      systemGenres={[]}
    />
  )

describe('SystemShelfOverlays', () => {
  it('renders nothing when no overlay is open', () => {
    const { container } = renderOverlays(makeActions())
    expect(container).toBeEmptyDOMElement()
  })

  it('shows the download modal and closes it', () => {
    const onClose = vi.fn()
    renderOverlays(makeActions(), { title: 'All books', params: { type: 'system' } }, onClose)
    expect(screen.getByTestId('download-modal')).toHaveTextContent('All books')
    fireEvent.click(screen.getByText('close-download'))
    expect(onClose).toHaveBeenCalled()
  })

  it('wires the bulk bar to the actions', () => {
    const actions = makeActions({ bulkMode: true, totalSelected: 3 })
    renderOverlays(actions)
    expect(screen.getByTestId('bulk-count')).toHaveTextContent('3')
    fireEvent.click(screen.getByText('add-to-campaign'))
    expect(actions.setShowAddToCampaign).toHaveBeenCalledWith(true)
    fireEvent.click(screen.getByText('bulk-edit'))
    expect(actions.setShowBulkEdit).toHaveBeenCalledWith(true)
    fireEvent.click(screen.getByText('apply-tags'))
    expect(actions.applyBulkTags).toHaveBeenCalledWith(['x'])
    fireEvent.click(screen.getByText('done'))
    expect(actions.bulk.exit).toHaveBeenCalled()
  })

  it('opens add-to-campaign with the selected books and closes it', () => {
    const actions = makeActions({ showAddToCampaign: true })
    renderOverlays(actions)
    expect(screen.getByTestId('add-to-campaign')).toHaveTextContent('book:b1')
    fireEvent.click(screen.getByText('close-campaign'))
    fireEvent.click(screen.getByText('added-campaign'))
    expect(actions.setShowAddToCampaign).toHaveBeenCalledTimes(2)
    expect(actions.setShowAddToCampaign).toHaveBeenCalledWith(false)
  })

  it('applies bulk edits and closes the editor', () => {
    const actions = makeActions({ showBulkEdit: true })
    renderOverlays(actions)
    expect(screen.getByTestId('bulk-edit-modal')).toHaveTextContent('1')
    fireEvent.click(screen.getByText('save-edit'))
    expect(actions.applyBookEdits).toHaveBeenCalledWith({ b1: { year: 1999 } })
    expect(actions.setShowBulkEdit).toHaveBeenCalledWith(false)
    fireEvent.click(screen.getByText('close-edit'))
    expect(actions.setShowBulkEdit).toHaveBeenCalledTimes(2)
  })
})
