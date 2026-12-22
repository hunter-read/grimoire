import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import { LuHeart } from 'react-icons/lu'
import type { Schema } from '../../api'
import TagListButton from './TagListButton'

export interface TagRowProps {
  tag: Schema<'TagListItem'>
  active: boolean
  favorite: boolean
  onSelect: (internal: string) => void
  onToggleFavorite: (tag: Schema<'TagListItem'>) => void
}

/**
 * One tag in the tags page's list: its favorite heart and its link. Memoized,
 * so choosing a tag among thousands redraws the two rows that change. Styled by
 * class (`.tag-row` in index.css) for the same reason: setting two dozen inline
 * styles on each was most of the cost of opening a long category.
 */
function TagRow({ tag, active, favorite: fav, onSelect, onToggleFavorite }: TagRowProps) {
  const { t } = useTranslation()
  return (
    <li className={active ? 'tag-row active' : 'tag-row'}>
      <button
        onClick={() => onToggleFavorite(tag)}
        title={fav ? t('tags.unfavorite') : t('tags.favorite')}
        // Named with the tag: the list holds a heart per row.
        aria-label={t(fav ? 'a11y.removeFromFavorites' : 'a11y.addToFavorites', {
          name: tag.display,
        })}
        className={fav ? 'tag-row-heart on' : 'tag-row-heart'}
      >
        <LuHeart size={13} fill={fav ? 'var(--gold)' : 'none'} />
      </button>
      <TagListButton tag={tag} active={active} onSelect={onSelect} />
    </li>
  )
}

export default memo(TagRow)
