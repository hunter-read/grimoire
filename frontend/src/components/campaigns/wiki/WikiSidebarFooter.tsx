import { useTranslation } from 'react-i18next'
import { LuTrash2, LuUpload, LuLayoutTemplate, LuArchiveRestore } from 'react-icons/lu'
import { campaigns } from '../../../api'
import WikiExportMenu from '../WikiExportMenu'
import { reportError } from './wikiViewHelpers'
import { sidebarBtn } from './wikiViewStyles'

type ExportFormat = Parameters<typeof campaigns.exportWiki>[1]

interface WikiSidebarFooterProps {
  campaignId: string
  /** Import and Templates write pages, so they need manage rights. */
  canImport: boolean
  multiSelecting: boolean
  onImport: () => void
  onBrowseTemplates: () => void
  onOpenTrash: () => void
  onBulkAction: () => void
}

/**
 * The bottom of the page list: Export, Import, Templates, the trash, and the
 * bulk action on a multiselection.
 */
export default function WikiSidebarFooter({
  campaignId,
  canImport,
  multiSelecting,
  onImport,
  onBrowseTemplates,
  onOpenTrash,
  onBulkAction,
}: WikiSidebarFooterProps) {
  const { t } = useTranslation()

  const exportWiki = async (format: ExportFormat) => {
    try {
      await campaigns.exportWiki(campaignId, format)
    } catch (e) {
      reportError(e)
    }
  }

  return (
    // Export is open to every member — a player can take their own copy of
    // the campaign with them, including from an archived one. Import writes,
    // so it stays owner-only and disappears once the campaign is archived.
    // All three are real buttons (issue #289): the dashed style these used
    // to wear read as an empty drop target rather than an action, and the
    // export formats now live behind the one Export button.
    <div
      style={{
        marginTop: 12,
        display: 'flex',
        flexDirection: 'column',
        gap: 8,
        flexShrink: 0,
      }}
    >
      <div style={{ display: 'flex', gap: 8 }}>
        <WikiExportMenu onExport={(f) => void exportWiki(f)} style={{ ...sidebarBtn, flex: 1 }} />
        {canImport && (
          // Import brings in whole pages, which has nothing to say to a
          // selection, so it greys out while one is active — the sidebar's
          // write action during multiselect is the delete below.
          <button
            onClick={onImport}
            disabled={multiSelecting}
            title={t('wiki.importTitle')}
            style={{
              ...sidebarBtn,
              flex: 1,
              opacity: multiSelecting ? 0.45 : 1,
              cursor: multiSelecting ? 'not-allowed' : 'pointer',
            }}
          >
            <LuUpload size={13} /> {t('wiki.import')}
          </button>
        )}
      </div>
      <div style={{ display: 'flex', gap: 8 }}>
        {/* Templates creates a page from an installed community note
            template, so it carries the same write gating as Import. */}
        {canImport && (
          <button
            onClick={onBrowseTemplates}
            title={t('wiki.templatesTitle')}
            style={{ ...sidebarBtn, flex: 1 }}
          >
            <LuLayoutTemplate size={13} /> {t('wiki.templates')}
          </button>
        )}
        {/* Every member may have deleted a page of their own, so the trash
            is open to all; what each can do there is the server's to say. */}
        <button
          onClick={onOpenTrash}
          title={t('wiki.trash.title')}
          style={{ ...sidebarBtn, flex: 1 }}
        >
          <LuArchiveRestore size={13} /> {t('wiki.trash.open')}
        </button>
      </div>
      {/* Bulk action on the selection. Animates in below Templates rather
          than appearing instantly, so a destructive button never lands under
          a cursor that was aiming at something else. */}
      {multiSelecting && (
        <button
          onClick={onBulkAction}
          style={{
            ...sidebarBtn,
            borderColor: 'var(--danger)',
            color: 'var(--danger)',
            // Reuses the app's shared fade-up keyframe.
            animation: 'fadeIn 180ms ease-out',
          }}
        >
          <LuTrash2 size={13} /> {t('wiki.deleteSelected')}
        </button>
      )}
    </div>
  )
}
