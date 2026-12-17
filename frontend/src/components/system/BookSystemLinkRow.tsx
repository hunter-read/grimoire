import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import { LuX } from 'react-icons/lu'

import { client } from '../../api'
import type { Schema } from '../../api'
import { categoryLabel, categoryOrderFor } from '../../constants'
import { systemPath } from '../../utils/armory'
import { systemDisplayName } from '../../utils/systemDisplayName'
import CategoryPicker from '../metadata/CategoryPicker'

type LinkedSystem = Schema<'BookSystemLinkRef'>

/**
 * One system a book is linked onto, in the book editor's "Also shown in" list:
 * a link to that shelf, the category the book stands under there, and a button
 * to take it off.
 *
 * The category is the link's own (issue #1062): picking one files the book
 * under it on that shelf only, never moving the file or changing where it
 * stands on its own shelf. The first option puts it back under its own.
 */
export interface BookSystemLinkRowProps {
  link: LinkedSystem
  /** The book's own category, which the link uses when it names none. */
  ownCategory: string
  busy: boolean
  /** A category slug, or null for the book's own. */
  onCategory: (category: string | null) => void
  onRemove: () => void
}

export default function BookSystemLinkRow({
  link,
  ownCategory,
  busy,
  onCategory,
  onRemove,
}: BookSystemLinkRowProps) {
  const { t } = useTranslation()
  // The shelf's categories, fetched the first time the picker is focused.
  const [shelfCategories, setShelfCategories] = useState<string[] | null>(null)
  const name = systemDisplayName(link)
  const current = link.category || ''

  const loadCategories = () => {
    if (shelfCategories) return
    setShelfCategories([])
    client
      .get('/systems/{system_id}/book-facets', { path: { system_id: link.id } })
      .then((facets) => setShelfCategories(facets.categories || []))
      // Tried again the next time the picker is focused.
      .catch(() => setShelfCategories(null))
  }

  // The built-in categories first, as the book editor offers them, so one the
  // shelf has no books in yet is picked rather than retyped as a look-alike;
  // then the shelf's own custom ones.
  const builtIn = categoryOrderFor(link.game_type)
  const custom = [...new Set([...(shelfCategories || []), current])]
    .filter((slug) => slug && !builtIn.includes(slug))
    .sort((a, b) => a.localeCompare(b))
  const options = [
    { value: '', label: t('bookLinks.ownCategory', { category: categoryLabel(ownCategory) }) },
    ...[...builtIn, ...custom].map((slug) => ({ value: slug, label: categoryLabel(slug) })),
  ]

  return (
    <li
      style={{
        display: 'flex',
        alignItems: 'center',
        flexWrap: 'wrap',
        gap: 6,
        fontSize: 12,
        padding: '4px 4px 4px 8px',
        borderRadius: 6,
        border: '1px solid var(--border)',
        background: 'var(--bg-card)',
      }}
    >
      <Link to={systemPath(link)} style={{ flex: '1 1 120px', minWidth: 0 }}>
        {name}
      </Link>
      <div
        style={{ flex: '0 1 220px', minWidth: 160 }}
        onFocusCapture={loadCategories}
        onClickCapture={loadCategories}
      >
        <CategoryPicker
          value={current}
          ariaLabel={t('bookLinks.category', { name })}
          options={options}
          onChange={(slug) => {
            if (!busy && slug !== current) onCategory(slug || null)
          }}
        />
      </div>
      <button
        type="button"
        disabled={busy}
        aria-label={t('bookLinks.remove', { name })}
        title={t('bookLinks.remove', { name })}
        onClick={onRemove}
        style={{
          background: 'none',
          border: 'none',
          color: 'var(--text-muted)',
          cursor: busy ? 'default' : 'pointer',
          display: 'flex',
          padding: 2,
        }}
      >
        <LuX size={12} aria-hidden="true" />
      </button>
    </li>
  )
}
