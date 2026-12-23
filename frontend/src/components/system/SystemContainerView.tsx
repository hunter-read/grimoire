import { useEffect, useState, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { LuArrowLeft, LuLibrary, LuPencil } from 'react-icons/lu'
import SystemCard from '../library/SystemCard'
import IndexedLayout from '../thumbIndex/IndexedLayout'
import PinButton from '../pins/PinButton'
import usePins from '../../hooks/usePins'
import { decadeKey, indexLetter } from '../../utils/thumbIndex'
import SystemSortFilterBar from '../library/SystemSortFilterBar'
import { applySystemSortFilter } from '../library/applySystemSortFilter'
import BulkActionBar from '../BulkActionBar'
import BulkEditModal from '../BulkEditModal'
import CoverUpload from './CoverUpload'
import type { CoverChange } from './CoverUpload'
import type { Schema } from '../../api'
import { useFavorites } from '../../context/FavoritesContext'
import useSavedFilters from '../../hooks/useSavedFilters'
import useSortFilterState from '../../hooks/useSortFilterState'
import useSystemLibrary from '../../hooks/useSystemLibrary'
import { systemDisplayName } from '../../utils/systemDisplayName'
import { systemCoverUrl } from '../../utils/systemCoverUrl'
import { savedFilterScope, systemPath } from '../../utils/armory'

/**
 * Detail view for a *container* system — a folder whose children are systems in
 * their own right rather than categories (issues #261, #262).
 *
 * Parent-system containers ("Dungeons & Dragons" holding 3e/4e/5e) and one-page
 * collections ("One Page RPGs" holding dozens of tiny games) share this view:
 * both present their children as a grid of system cards, so navigating into a
 * container feels the same as the main library grid rather than dropping into a
 * flat book list.
 *
 * The children get the main library's toolbar - name search, sort, filters,
 * saved presets, multi-select and view mode (issue #500) - since a container is
 * a smaller library in its own right.
 *
 * The container's own books - its `shared-library/` folder, and books linked
 * onto it (issue #446) - are rendered underneath as `books`, by the caller,
 * which owns the normal book-list rendering.
 *
 * @param onChildrenChange  (updater) => void, patches the children after a bulk
 *   tag or edit so the grid updates without a refetch
 */
type ChildSystem = Schema<'SystemSummary'>

export interface SystemContainerViewProps {
  system: Schema<'SystemDetail'>
  viewMode: string
  onCycleViewMode: () => void
  canEdit?: boolean
  backLabel?: string
  onBack: () => void
  onCoverChange?: (cover: CoverChange) => void
  onChildrenChange: (update: (children: ChildSystem[]) => ChildSystem[]) => void
  /** Shown above the systems: that a scan has since changed them. */
  notice?: ReactNode
  /** The container's own book shelf, shown under its systems; omitted when it has none. */
  books?: ReactNode
  /** The book shelf below is selecting: this grid leaves select mode, so only one bar shows. */
  booksSelecting?: boolean
  /** Called as this grid enters or leaves select mode, so the book shelf can leave its own. */
  onSelectingChange?: (selecting: boolean) => void
}

export default function SystemContainerView({
  system,
  viewMode,
  onCycleViewMode,
  canEdit = false,
  backLabel,
  onBack,
  onCoverChange,
  onChildrenChange,
  notice,
  books,
  booksSelecting = false,
  onSelectingChange,
}: SystemContainerViewProps) {
  const { t, i18n } = useTranslation()
  const pins = usePins('systems')
  const { isFavorite } = useFavorites()
  const [editingCover, setEditingCover] = useState(false)
  const [showBulkEdit, setShowBulkEdit] = useState(false)
  const children = system.children || []
  const library = useSystemLibrary(children, onChildrenChange)
  const { bulk } = library
  // One select mode at a time on a page holding both systems and books: each
  // has its own action bar, and two stacked at the bottom act on different
  // selections. Entering one leaves the other.
  useEffect(() => {
    onSelectingChange?.(bulk.bulkMode)
    // Reports this grid's own transitions only.
  }, [bulk.bulkMode]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (booksSelecting && bulk.bulkMode) bulk.exit()
    // Reacts to the shelf entering select mode, not to this grid's own entry.
  }, [booksSelecting]) // eslint-disable-line react-hooks/exhaustive-deps
  // An Armory container offers the Armory's presets, not the Library's.
  const systemFilters = useSavedFilters(savedFilterScope('systems', system.game_type))
  // Kept per container, so coming back from a child restores this grid's own
  // search and filters rather than the main library's.
  const [sortFilter, setSortFilter] = useSortFilterState(
    `grimoire:system:${system.id}:sortFilter`,
    systemFilters
  )
  const sortKey = sortFilter.sort || 'name'
  const shown = applySystemSortFilter(children, sortFilter, {
    isFavorite: (id: string) => isFavorite('system', id),
  })
  // A nested container holds systems rather than books, so like the main
  // library it never takes part in a bulk selection or a shift-click range.
  const selectable = shown.filter((s) => !s.container_kind)
  const coverUrl = systemCoverUrl(system)
  const compact = viewMode === 'compact'
  const list = viewMode === 'list'
  const minCard = compact ? '130px' : '220px'

  return (
    <div
      className="fade-in"
      style={{ display: 'flex', flexDirection: 'column', minHeight: '100%' }}
    >
      <div
        style={{
          padding: 'clamp(20px, 4vw, 32px) clamp(16px, 4vw, 40px)',
          maxWidth: 1400,
          width: '100%',
          margin: '0 auto',
          boxSizing: 'border-box',
          flex: 1,
        }}
      >
        <button
          onClick={onBack}
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            background: 'none',
            border: 'none',
            color: 'var(--text-dim)',
            cursor: 'pointer',
            padding: 0,
            marginBottom: 16,
            fontSize: 14,
          }}
        >
          <LuArrowLeft size={16} />
          {backLabel || t('systemDetail.backToLibrary')}
        </button>

        {notice}

        <div
          style={{
            display: 'flex',
            alignItems: 'flex-end',
            justifyContent: 'space-between',
            flexWrap: 'wrap',
            gap: 12,
            marginBottom: 8,
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 14, minWidth: 0 }}>
            {coverUrl ? (
              <img
                src={coverUrl}
                alt=""
                style={{
                  width: 60,
                  height: 80,
                  objectFit: 'cover',
                  borderRadius: 6,
                  border: '1px solid var(--border)',
                  flexShrink: 0,
                  display: 'block',
                }}
              />
            ) : (
              <LuLibrary size={22} color="var(--gold-dim)" style={{ flexShrink: 0 }} />
            )}
            <h1 style={{ fontSize: 28, margin: 0, minWidth: 0, overflowWrap: 'anywhere' }}>
              {systemDisplayName(system)}
            </h1>
          </div>
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <PinButton
              name={systemDisplayName(system)}
              pinned={pins.isPinned(system.id)}
              onToggle={() => void pins.toggle(system.id)}
              style={{ height: 32, padding: '0 10px', borderRadius: 6, fontSize: 13 }}
            />
            {canEdit && (
              <button
                onClick={() => setEditingCover((v) => !v)}
                title={t('systemEditor.uploadCover')}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 6,
                  padding: '6px 12px',
                  borderRadius: 6,
                  background: 'none',
                  border: '1px solid var(--border)',
                  color: 'var(--text-dim)',
                  fontSize: 13,
                  cursor: 'pointer',
                }}
              >
                <LuPencil size={13} /> {t('systemEditor.uploadCover')}
              </button>
            )}
          </div>
        </div>

        <p
          style={{
            color: 'var(--text-dim)',
            fontSize: 15,
            fontFamily: 'Alegreya, serif',
            fontStyle: 'italic',
            marginBottom: 20,
          }}
        >
          {system.description || t('systemContainer.subtitle', { count: children.length })}
        </p>

        {canEdit && editingCover && (
          <div
            style={{
              background: 'var(--bg-card)',
              border: '1px solid var(--border)',
              borderRadius: 10,
              padding: 20,
              marginBottom: 24,
            }}
          >
            <CoverUpload system={system} onChange={onCoverChange} />
          </div>
        )}

        {children.length > 0 && (
          <SystemSortFilterBar
            systems={children}
            tags={library.allTags}
            state={sortFilter}
            onChange={setSortFilter}
            saved={systemFilters}
            bulk={bulk}
            canEdit={canEdit}
            viewMode={viewMode}
            onCycleViewMode={onCycleViewMode}
          />
        )}

        {children.length === 0 ? (
          <p style={{ color: 'var(--text-muted)' }}>{t('systemContainer.empty')}</p>
        ) : shown.length === 0 ? (
          <p style={{ color: 'var(--text-muted)', fontStyle: 'italic' }}>
            {t('systemContainer.noMatch')}
          </p>
        ) : (
          <IndexedLayout
            items={shown}
            enabled={sortKey === 'name' || sortKey === 'year'}
            keyOf={(child) =>
              sortKey === 'year' ? decadeKey(child.year) : indexLetter(child.name, i18n?.language)
            }
            nameOf={(child) => child.name}
            scope={`system-${system.id}`}
            railLabel={t('thumbIndex.jumpSystems')}
            describe={(run) => t('thumbIndex.systems', { count: run.count })}
            formatLabel={(label) => (label === '#' && sortKey === 'year' ? '?' : label)}
            renderItems={(rows, anchorOf) => (
              <ul
                role="list"
                className="card-list"
                style={
                  list
                    ? { display: 'flex', flexDirection: 'column', gap: 8 }
                    : {
                        display: 'grid',
                        gridTemplateColumns: `repeat(auto-fill, minmax(${minCard}, 1fr))`,
                        gap: compact ? 12 : 20,
                      }
                }
              >
                {rows.map((child) => (
                  <li key={child.id} {...anchorOf(child)}>
                    <SystemCard
                      system={child}
                      to={systemPath(child)}
                      compact={compact}
                      list={list}
                      selectable={bulk.bulkMode}
                      selected={bulk.selectedIds.has(child.id)}
                      onToggleSelect={(mods) =>
                        bulk.toggleItem(child.id, {
                          ...mods,
                          orderedIds: selectable.map((s) => s.id),
                        })
                      }
                    />
                  </li>
                ))}
              </ul>
            )}
          />
        )}

        {books && (
          <section aria-labelledby="container-books-heading" style={{ marginTop: 40 }}>
            {books}
          </section>
        )}
      </div>

      {bulk.bulkMode && (
        <BulkActionBar
          count={bulk.count}
          onApplyTags={library.applyTags}
          onBulkEdit={() => setShowBulkEdit(true)}
          onDone={bulk.exit}
          applying={library.applying}
        />
      )}

      {showBulkEdit && (
        <BulkEditModal
          type="system"
          items={library.selectedSystems}
          onClose={() => setShowBulkEdit(false)}
          onSaved={(edited) => {
            library.applyEdits(edited)
            setShowBulkEdit(false)
          }}
        />
      )}
    </div>
  )
}
