import { useTranslation } from 'react-i18next'
import type { Schema } from '../../api'
import { isModifiedClick } from '../CardLink'

export interface TagListButtonProps {
  tag: Pick<Schema<'TagListItem'>, 'internal' | 'display' | 'count'>
  active: boolean
  onSelect: (internal: string) => void
}

/**
 * One tag in the tags page's left-hand list. Selecting a tag is a URL change
 * (`/tags?tag=<internal>`), so the row is a real link: a plain click selects it
 * in place while middle click and ctrl/cmd-click open it in a new tab (issue
 * #313).
 *
 * A plain anchor rather than the router's `Link`: each `Link` redraws on every
 * navigation, and here choosing a tag is one, in a list of thousands.
 */
export default function TagListButton({ tag, active, onSelect }: TagListButtonProps) {
  const { t } = useTranslation()
  return (
    <a
      href={`/tags?tag=${encodeURIComponent(tag.internal)}`}
      onClick={(e) => {
        if (isModifiedClick(e)) return
        e.preventDefault()
        onSelect(tag.internal)
      }}
      // The selected tag of the list, not a page of its own.
      aria-current={active ? 'true' : undefined}
      className="tag-row-link"
    >
      <span className="tag-row-name">{tag.display}</span>
      {/* A bare number after the name reads as part of it; say what it counts. */}
      <span aria-hidden="true" className="tag-row-count">
        {tag.count}
      </span>
      <span className="sr-only">, {t('a11y.discover.itemCount', { count: tag.count })}</span>
    </a>
  )
}
