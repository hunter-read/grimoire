import { memo, useDeferredValue } from 'react'
import { useTranslation } from 'react-i18next'
import { LuChevronDown } from 'react-icons/lu'
import type { Schema } from '../../api'
import TagRow, { type TagRowProps } from './TagRow'

export interface TagCategoryProps extends Pick<TagRowProps, 'onSelect' | 'onToggleFavorite'> {
  category: string
  tags: Schema<'TagListItem'>[]
  collapsed: boolean
  onToggle: (category: string) => void
  /** The selected tag, when it is one of these. */
  activeTag: string | null
  isFavorite: (tag: Schema<'TagListItem'>) => boolean
}

const NONE: Schema<'TagListItem'>[] = []

/**
 * One category of the tags page's list: a heading that opens and closes it,
 * over its tags. The tags follow a moment after the heading, drawn in the
 * background: there can be thousands, and the page should answer meanwhile.
 */
function TagCategory({
  category,
  tags,
  collapsed,
  onToggle,
  activeTag,
  isFavorite,
  onSelect,
  onToggleFavorite,
}: TagCategoryProps) {
  const { t } = useTranslation()
  const drawn = useDeferredValue(collapsed ? NONE : tags, NONE)
  return (
    <div>
      <h2 style={plainHeading}>
        <button
          type="button"
          onClick={() => onToggle(category)}
          aria-expanded={!collapsed}
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 4,
            width: '100%',
            padding: '8px 8px 4px',
            background: 'none',
            border: 'none',
            cursor: 'pointer',
            fontSize: 11,
            fontWeight: 700,
            textTransform: 'uppercase',
            letterSpacing: '0.06em',
            color: 'var(--text-muted)',
            textAlign: 'left',
          }}
        >
          <LuChevronDown
            size={13}
            aria-hidden="true"
            style={{
              transition: 'transform 0.15s',
              transform: collapsed ? 'rotate(-90deg)' : 'none',
              flexShrink: 0,
            }}
          />
          {t(`tags.category_${category}`, { defaultValue: category })}
          <span style={{ color: 'var(--text-muted)', opacity: 0.7 }}>({tags.length})</span>
        </button>
      </h2>
      {!collapsed && (
        <ul role="list" style={{ listStyle: 'none', margin: 0, padding: 0 }}>
          {drawn.map((tag) => (
            <TagRow
              key={tag.internal}
              tag={tag}
              active={tag.internal === activeTag}
              favorite={isFavorite(tag)}
              onSelect={onSelect}
              onToggleFavorite={onToggleFavorite}
            />
          ))}
        </ul>
      )}
    </div>
  )
}

// A heading that keeps the look of the control inside it.
const plainHeading = {
  margin: 0,
  font: 'inherit',
  color: 'inherit',
  letterSpacing: 'normal',
}

export default memo(TagCategory)
