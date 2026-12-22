import { memo, useCallback, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LuSearch, LuHeart, LuArrowDownUp, LuArrowUp, LuArrowDown } from 'react-icons/lu'
import type { Schema } from '../../api'
import { getUserPrefs, saveUserPref } from '../../hooks/useUserPrefs'
import { shouldAutoCollapse } from '../../utils/autoCollapse'
import TagCategory, { type TagCategoryProps } from './TagCategory'

const CATS_COLLAPSED_KEY = 'tagsCategoryCollapsed'

type TagListItem = Schema<'TagListItem'>

// Category order for the grouped tag list: Shared always on top, then the
// resource types in their canonical order.
const CATEGORY_ORDER = ['shared', 'system', 'book', 'map', 'token', 'audio', 'model']

export interface TagListProps extends Pick<
  TagCategoryProps,
  'activeTag' | 'isFavorite' | 'onSelect' | 'onToggleFavorite'
> {
  tags: TagListItem[]
}

/**
 * The left side of the tags page: every tag, grouped by category, with a text
 * filter, a favorites-only toggle and sorting.
 *
 * It keeps its own filter and sort, and is memoized, so neither side of the page
 * redraws for the other: a library can hold thousands of tags.
 */
function TagList({ tags, activeTag, isFavorite, onSelect, onToggleFavorite }: TagListProps) {
  const { t } = useTranslation()
  const [filter, setFilter] = useState('')
  const [favOnly, setFavOnly] = useState(false)
  const [sort, setSort] = useState('name') // 'name' | 'count'
  const [order, setOrder] = useState('asc')
  // Per-category collapse state for the left list, persisted in user prefs.
  // Null until the user toggles a category; the list then follows the default
  // below (collapsed when it is long).
  const [chosenCollapsedCats, setCollapsedCats] = useState<Set<string> | null>(() => {
    const saved = getUserPrefs()[CATS_COLLAPSED_KEY] as Record<string, boolean> | undefined
    return saved ? new Set(Object.keys(saved).filter((c) => saved[c])) : null
  })

  // Filter + sort, then bucket by category (Shared first). Groups with no
  // matching tags are dropped.
  const groups = useMemo(() => {
    const q = filter.trim().toLowerCase()
    const list = tags.filter((tg) => {
      if (favOnly && !isFavorite(tg)) return false
      if (!q) return true
      return tg.internal.includes(q) || tg.display.toLowerCase().includes(q)
    })
    const dir = order === 'asc' ? 1 : -1
    const sorted = [...list].sort((a, b) => {
      if (sort === 'count') return (a.count - b.count) * dir || a.display.localeCompare(b.display)
      return a.display.localeCompare(b.display) * dir
    })
    const byCat = new Map<string, TagListItem[]>()
    for (const tg of sorted) {
      const cat = CATEGORY_ORDER.includes(tg.category) ? tg.category : 'shared'
      if (!byCat.has(cat)) byCat.set(cat, [])
      byCat.get(cat)!.push(tg)
    }
    return CATEGORY_ORDER.filter((c) => byCat.has(c)).map((c) => ({
      category: c,
      tags: byCat.get(c)!,
    }))
  }, [tags, filter, favOnly, sort, order, isFavorite])

  const totalVisible = useMemo(() => groups.reduce((n, g) => n + g.tags.length, 0), [groups])
  const narrowed = favOnly || filter.trim() !== ''

  // Counted on what is visible, so narrowing the list with the filter opens
  // the groups holding the matches. The selected tag's group stays open.
  const activeCategory = useMemo(() => {
    const cat = tags.find((tg) => tg.internal === activeTag)?.category
    return cat !== undefined && CATEGORY_ORDER.includes(cat) ? cat : cat && 'shared'
  }, [tags, activeTag])
  const collapsedCats = useMemo(() => {
    if (chosenCollapsedCats) return chosenCollapsedCats
    if (!shouldAutoCollapse(totalVisible, groups.length)) return new Set<string>()
    return new Set(CATEGORY_ORDER.filter((c) => c !== activeCategory))
  }, [chosenCollapsedCats, totalVisible, groups, activeCategory])

  const collapsedRef = useRef(collapsedCats)
  collapsedRef.current = collapsedCats
  const toggleCat = useCallback((cat: string) => {
    const next = new Set(collapsedRef.current)
    if (next.has(cat)) next.delete(cat)
    else next.add(cat)
    const map: Record<string, boolean> = {}
    for (const c of next) map[c] = true
    saveUserPref(CATS_COLLAPSED_KEY, map)
    setCollapsedCats(next)
  }, [])

  return (
    <>
      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {narrowed ? t('a11y.discover.tagsShown', { count: totalVisible }) : ''}
      </div>
      {/* A set of links that pick the tag shown beside it. */}
      <nav
        aria-label={t('tags.title')}
        className="tags-list-panel"
        style={{
          display: 'flex',
          flexDirection: 'column',
          border: '1px solid var(--border)',
          borderRadius: 10,
          background: 'var(--bg-panel)',
          overflow: 'hidden',
        }}
      >
        {/* Filter + favorites toggle */}
        <div
          style={{
            display: 'flex',
            gap: 6,
            padding: 10,
            borderBottom: '1px solid var(--border)',
          }}
        >
          <div style={{ position: 'relative', flex: 1 }}>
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
              type="text"
              aria-label={t('tags.searchPlaceholder')}
              placeholder={t('tags.searchPlaceholder')}
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
              style={{
                width: '100%',
                fontSize: 13,
                padding: '6px 10px 6px 30px',
                borderRadius: 6,
                border: '1px solid var(--border-control)',
                background: 'var(--bg-card)',
                boxSizing: 'border-box',
              }}
            />
          </div>
          <button
            onClick={() => setFavOnly((v) => !v)}
            aria-pressed={favOnly}
            title={t('tags.favoritesOnly')}
            aria-label={t('tags.favoritesOnly')}
            style={{
              ...ctrlBtn,
              color: favOnly ? 'var(--gold)' : 'var(--text-dim)',
              borderColor: favOnly ? 'var(--gold-dim)' : 'var(--border)',
            }}
          >
            <LuHeart size={14} fill={favOnly ? 'var(--gold)' : 'none'} />
          </button>
        </div>

        {/* Sort controls — connected select + order button (matches SortFilterBar) */}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            padding: '8px 10px',
            borderBottom: '1px solid var(--border)',
            fontSize: 12,
            color: 'var(--text-muted)',
          }}
        >
          <span
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
              textTransform: 'uppercase',
              letterSpacing: '0.06em',
              fontWeight: 600,
            }}
          >
            <LuArrowDownUp size={12} />
            {t('sortFilter.sort')}
          </span>
          <div style={{ display: 'flex' }}>
            <select
              aria-label={t('sortFilter.sort')}
              value={sort}
              onChange={(e) => setSort(e.target.value)}
              style={{
                fontSize: 12,
                padding: '4px 6px',
                borderRadius: 6,
                borderTopRightRadius: 0,
                borderBottomRightRadius: 0,
                border: '1px solid var(--border-control)',
                borderRight: 'none',
                background: 'var(--bg-card)',
                color: 'var(--text)',
              }}
            >
              <option value="name">{t('tags.sortName')}</option>
              <option value="count">{t('tags.sortCount')}</option>
            </select>
            <button
              type="button"
              onClick={() => setOrder((o) => (o === 'asc' ? 'desc' : 'asc'))}
              aria-label={order === 'asc' ? t('sortFilter.ascending') : t('sortFilter.descending')}
              title={order === 'asc' ? t('sortFilter.ascending') : t('sortFilter.descending')}
              style={{
                display: 'inline-flex',
                alignItems: 'center',
                justifyContent: 'center',
                padding: '4px 7px',
                borderRadius: 6,
                borderTopLeftRadius: 0,
                borderBottomLeftRadius: 0,
                border: '1px solid var(--border)',
                background: 'var(--bg-card)',
                color: 'var(--text)',
                cursor: 'pointer',
              }}
            >
              {order === 'asc' ? <LuArrowUp size={13} /> : <LuArrowDown size={13} />}
            </button>
          </div>
        </div>

        {/* Grouped by category; scrolls within the panel. */}
        <div className="tags-list-scroll" style={{ flex: 1, overflowY: 'auto', padding: 6 }}>
          {groups.map((g) => (
            <TagCategory
              key={g.category}
              category={g.category}
              tags={g.tags}
              collapsed={collapsedCats.has(g.category)}
              onToggle={toggleCat}
              activeTag={g.category === activeCategory ? activeTag : null}
              isFavorite={isFavorite}
              onSelect={onSelect}
              onToggleFavorite={onToggleFavorite}
            />
          ))}
          {totalVisible === 0 && (
            <div style={{ padding: 16, color: 'var(--text-muted)', fontSize: 13 }}>
              {t('tags.noMatches')}
            </div>
          )}
        </div>
      </nav>
    </>
  )
}

const ctrlBtn = {
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
  width: 32,
  height: 32,
  borderRadius: 6,
  background: 'var(--bg-card)',
  border: '1px solid var(--border)',
  cursor: 'pointer',
  flexShrink: 0,
}

export default memo(TagList)
