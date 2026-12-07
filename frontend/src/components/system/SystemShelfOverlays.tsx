import type { Schema } from '../../api'
import DownloadArchiveModal from '../DownloadArchiveModal'
import BulkActionBar from '../BulkActionBar'
import AddToCampaignModal from '../AddToCampaignModal'
import BulkEditModal from '../BulkEditModal'
import type { SystemBulkActions } from '../../hooks/useSystemBulkActions'
import type { ShelfDownload } from './BookFolderGroup'

type Book = Schema<'BookOut'>

export interface SystemShelfOverlaysProps {
  downloadModal: ShelfDownload | null
  onCloseDownload: () => void
  actions: SystemBulkActions
  existingCategories: string[]
  systemGenres: string[]
}

/**
 * Overlays and dialogs the system shelf opens: the archive download, the bulk
 * action bar and its merge / add-to-campaign / bulk-edit dialogs.
 * Fixed-position, so placement is free. Extracted from SystemDetailView.
 */
export default function SystemShelfOverlays({
  downloadModal,
  onCloseDownload,
  actions,
  existingCategories,
  systemGenres,
}: SystemShelfOverlaysProps) {
  const {
    bulk,
    bulkMode,
    totalSelected,
    bulkApplying,
    applyBulkTags,
    showAddToCampaign,
    setShowAddToCampaign,
    showBulkEdit,
    setShowBulkEdit,
    merge,
    selectedBookObjects,
    applyBookEdits,
  } = actions

  return (
    <>
      {downloadModal && (
        <DownloadArchiveModal
          title={downloadModal.title}
          params={downloadModal.params}
          onClose={onCloseDownload}
        />
      )}
      {bulkMode && (
        <BulkActionBar
          count={totalSelected}
          applying={bulkApplying}
          onApplyTags={applyBulkTags}
          onAddToCampaign={() => setShowAddToCampaign(true)}
          onBulkEdit={() => setShowBulkEdit(true)}
          {...merge.barProps}
          onDone={bulk.exit}
        />
      )}
      {merge.dialog}

      {showAddToCampaign && (
        <AddToCampaignModal
          items={selectedBookObjects().map((b) => ({ resource_type: 'book', resource_id: b.id }))}
          onClose={() => setShowAddToCampaign(false)}
          onAdded={() => setShowAddToCampaign(false)}
        />
      )}

      {showBulkEdit && (
        <BulkEditModal
          type="book"
          items={selectedBookObjects()}
          existingCategories={existingCategories}
          systemGenres={systemGenres}
          onClose={() => setShowBulkEdit(false)}
          onSaved={(edited: Record<string, Partial<Book>>) => {
            applyBookEdits(edited)
            setShowBulkEdit(false)
          }}
        />
      )}
    </>
  )
}
