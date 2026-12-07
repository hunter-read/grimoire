import { useTranslation } from 'react-i18next'
import { LuPencil, LuSearch, LuX, LuDownload } from 'react-icons/lu'
import type { Schema } from '../../api'
import Spinner from '../Spinner'
import CollapseExpandButtons from '../CollapseExpandButtons'
import ToolbarButton from '../ToolbarButton'
import RescanButton from '../RescanButton'
import FavoriteButton from '../FavoriteButton'
import PinButton from '../pins/PinButton'
import type { SystemSearch } from '../../hooks/useSystemSearch'
import type { ShelfCollapse } from '../../hooks/useShelfCollapse'
import SystemLinks from './SystemLinks'
import CategoryGroupToggle from './CategoryGroupToggle'
import type { ShelfDownload } from './BookFolderGroup'

export interface SystemHeaderActionsProps {
  system: Schema<'SystemDetail'>
  /** On the Compendium tab, which has its own search and no shelf to arrange. */
  onCompendium: boolean
  search: SystemSearch
  pinned: boolean
  onTogglePin: () => void
  canEditSystemMeta: boolean
  editing: boolean
  onToggleEditing: () => void
  onDownload: (download: ShelfDownload) => void
  isEditor: boolean
  grouped: boolean
  onToggleGrouped: (grouped: boolean) => void
  collapse: ShelfCollapse
}

/**
 * The right of the system page's header: the system's links, the in-system
 * search box, and its two button rows. Extracted from SystemDetailView.
 */
export default function SystemHeaderActions({
  system,
  onCompendium,
  search,
  pinned,
  onTogglePin,
  canEditSystemMeta,
  editing,
  onToggleEditing,
  onDownload,
  isEditor,
  grouped,
  onToggleGrouped,
  collapse,
}: SystemHeaderActionsProps) {
  const { t } = useTranslation()
  const { searchQuery, searchResults, searching, handleSearchInput, clearSearch } = search
  const { collapsedCats, collapsedSubfolders, allCollapsed, collapseAll, expandAll } = collapse

  return (
    <div
      className="system-header-panel"
      style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'stretch',
        gap: 8,
        minWidth: 0,
      }}
    >
      <SystemLinks system={system} />
      {/* Search bar - the books', so not on the Compendium tab, which
          has its own. */}
      <div style={{ position: 'relative', display: onCompendium ? 'none' : undefined }}>
        <LuSearch
          size={13}
          style={{
            position: 'absolute',
            left: 10,
            top: '50%',
            transform: 'translateY(-50%)',
            color: 'var(--text-muted)',
            pointerEvents: 'none',
          }}
        />
        <input
          id="system-detail-search"
          type="search"
          name="q"
          autoComplete="off"
          aria-label={t('systemDetail.searchWithin', { name: system.name })}
          value={searchQuery}
          onChange={handleSearchInput}
          placeholder={t('systemDetail.searchWithin', { name: system.name })}
          style={{
            width: '100%',
            fontSize: 13,
            padding: '6px 28px 6px 30px',
            borderRadius: 6,
            border: '1px solid var(--border-control)',
            background: 'var(--bg-card)',
            boxSizing: 'border-box',
          }}
        />
        {searching && (
          <div
            style={{
              position: 'absolute',
              right: 8,
              top: '50%',
              transform: 'translateY(-50%)',
            }}
          >
            <Spinner size={14} />
          </div>
        )}
        {searchQuery && !searching && (
          <button
            type="button"
            onClick={clearSearch}
            aria-label={t('common.clearSearch')}
            title={t('common.clearSearch')}
            style={{
              position: 'absolute',
              right: 8,
              top: '50%',
              transform: 'translateY(-50%)',
              background: 'none',
              border: 'none',
              cursor: 'pointer',
              color: 'var(--text-muted)',
              display: 'flex',
              padding: 0,
            }}
          >
            <LuX size={12} />
          </button>
        )}
      </div>
      {/* Group 1: Favorite, Edit, Select Multiple, Download All, Rescan */}
      <div className="system-btn-row" style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
        <FavoriteButton
          type="system"
          id={system.id}
          style={{
            position: 'static',
            background: 'var(--bg-card)',
            border: '1px solid var(--border)',
            width: 32,
            height: 32,
            borderRadius: 6,
          }}
        />
        <PinButton
          name={system.name}
          pinned={pinned}
          onToggle={onTogglePin}
          style={{ height: 32, padding: '0 10px', borderRadius: 6, fontSize: 13 }}
        />
        {canEditSystemMeta && (
          <ToolbarButton
            icon={<LuPencil size={13} />}
            label={editing ? t('systemDetail.done') : t('common.edit')}
            onClick={onToggleEditing}
            active={editing}
          />
        )}
        <ToolbarButton
          icon={<LuDownload size={13} />}
          label={t('systemDetail.downloadAll')}
          onClick={() =>
            onDownload({
              title: t('systemDetail.downloadAllTitle'),
              params: { type: 'system', id: system.id },
            })
          }
          title={t('systemDetail.downloadAllTitle')}
        />
        {isEditor && (
          <RescanButton
            scope={system.scope_path || null}
            compact={false}
            label={t('rescan.button.label')}
          />
        )}
      </div>
      {/* Group 2: View switcher, Grouping toggle, Collapse / Expand all */}
      <div
        className="system-btn-row"
        style={{ display: onCompendium ? 'none' : 'flex', alignItems: 'center', gap: 8 }}
      >
        <CategoryGroupToggle grouped={grouped} onToggle={onToggleGrouped} />
        <CollapseExpandButtons
          onCollapseAll={collapseAll}
          onExpandAll={expandAll}
          collapseDisabled={!!searchResults || !grouped || allCollapsed}
          expandDisabled={
            !!searchResults || !grouped || (!collapsedCats.size && !collapsedSubfolders.size)
          }
        />
      </div>
    </div>
  )
}
