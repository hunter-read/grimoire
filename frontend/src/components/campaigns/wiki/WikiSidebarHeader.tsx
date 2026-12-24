import type { Dispatch, SetStateAction } from 'react'
import { useTranslation } from 'react-i18next'
import { LuPlus, LuSearch, LuEyeOff, LuUser, LuX, LuMap } from 'react-icons/lu'
import { draftKey, hasDraft } from '../../../utils/noteDrafts'
import DraftNotice from '../DraftNotice'
import { ghostBtn, goldBtn } from '../wikiShared'
import { filterChip } from './wikiViewStyles'

interface WikiSidebarHeaderProps {
  campaignId: string
  userId: string | undefined
  creating: boolean
  /** False on a locked or archived campaign, which takes no new pages. */
  canCreate: boolean
  startCreate: (parentId?: string, pageType?: string) => void
  query: string
  setQuery: Dispatch<SetStateAction<string>>
  isSharedCampaign: boolean
  onlyMine: boolean
  setOnlyMine: Dispatch<SetStateAction<boolean>>
  showHidden: boolean
  setShowHidden: Dispatch<SetStateAction<boolean>>
  multiSelecting: boolean
  selectedCount: number
  clearSelection: () => void
}

/**
 * The top of the page list, pinned above the tree: New Page and New map page,
 * the unsaved-draft notice, search, the filters, and the multiselect summary.
 */
export default function WikiSidebarHeader({
  campaignId,
  userId,
  creating,
  canCreate,
  startCreate,
  query,
  setQuery,
  isSharedCampaign,
  onlyMine,
  setOnlyMine,
  showHidden,
  setShowHidden,
  multiSelecting,
  selectedCount,
  clearSelection,
}: WikiSidebarHeaderProps) {
  const { t } = useTranslation()
  return (
    <>
      {canCreate && (
        <div style={{ display: 'flex', gap: 6, marginBottom: 10, flexShrink: 0 }}>
          <button
            onClick={() => startCreate('')}
            style={{ ...goldBtn, flex: 1, justifyContent: 'center' }}
          >
            <LuPlus size={14} /> {t('wiki.newPage')}
          </button>
          {/* A page built around a map, with pins linking to other pages. */}
          <button
            onClick={() => startCreate('', 'map')}
            aria-label={t('wikiMap.newMapPage')}
            title={t('wikiMap.newMapPage')}
            style={{ ...ghostBtn, justifyContent: 'center', padding: '7px 10px' }}
          >
            <LuMap size={14} />
          </button>
        </div>
      )}

      {canCreate && !creating && hasDraft(draftKey(userId, campaignId, null)) && (
        <DraftNotice message={t('wiki.draft.newPage')} onReview={() => startCreate()} />
      )}

      <div style={{ position: 'relative', marginBottom: 10, flexShrink: 0 }}>
        <LuSearch
          size={13}
          style={{
            position: 'absolute',
            left: 9,
            top: '50%',
            transform: 'translateY(-50%)',
            color: 'var(--text-muted)',
          }}
        />
        <input
          type="search"
          autoComplete="off"
          aria-label={t('wiki.searchPlaceholder')}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t('wiki.searchPlaceholder')}
          style={{
            width: '100%',
            padding: '6px 8px 6px 28px',
            background: 'var(--bg-deep)',
            border: '1px solid var(--border-control)',
            borderRadius: 8,
            color: 'var(--text)',
            fontSize: 13,
            boxSizing: 'border-box',
          }}
        />
      </div>

      {/* Filters. Plain toggles rather than saved filters — they answer "what
          am I looking at right now", and are not meant to persist. Both are
          about telling your notes apart from other people's, so neither has
          anything to say in a personal campaign. */}
      {isSharedCampaign && (
        <div style={{ display: 'flex', gap: 6, marginBottom: 10, flexShrink: 0 }}>
          <button
            type="button"
            onClick={() => setOnlyMine((v) => !v)}
            aria-pressed={onlyMine}
            title={t('wiki.filterMineTitle')}
            style={filterChip(onlyMine)}
          >
            <LuUser size={12} /> {t('wiki.filterMine')}
          </button>
          <button
            type="button"
            onClick={() => setShowHidden((v) => !v)}
            aria-pressed={showHidden}
            title={t('wiki.filterHiddenTitle')}
            style={filterChip(showHidden)}
          >
            <LuEyeOff size={12} /> {t('wiki.filterHidden')}
          </button>
        </div>
      )}

      {/* Multiselect summary — only present while a selection exists. */}
      {multiSelecting && (
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            marginBottom: 10,
            flexShrink: 0,
            fontSize: 12,
            color: 'var(--text-dim)',
          }}
        >
          <span role="status" style={{ flex: 1 }}>
            {t('wiki.selectedCount', { count: selectedCount })}
          </span>
          <button
            type="button"
            onClick={clearSelection}
            aria-label={t('wiki.clearSelection')}
            title={t('wiki.clearSelection')}
            style={{
              display: 'inline-flex',
              background: 'none',
              border: 'none',
              padding: 0,
              cursor: 'pointer',
              color: 'var(--text-muted)',
            }}
          >
            <LuX size={13} />
          </button>
        </div>
      )}
    </>
  )
}
