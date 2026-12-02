import { useTranslation } from 'react-i18next'
import { LuBookOpen } from 'react-icons/lu'
import type { Shelf } from './mediaConfig'

/**
 * Says a gallery folder or item lives in a book folder - under `books/` or the
 * armory - rather than in the gallery's own `maps/`, `tokens/` or `audio/`
 * folder (issue #1008). Such files are read into the gallery by a library
 * setting and stay on their book shelf too, so moving, renaming or deleting one
 * happens there; the badge is how someone browsing the gallery finds out.
 */
export default function ShelfBadge({
  shelf,
  compact = false,
}: {
  shelf: Shelf
  compact?: boolean
}) {
  const { t } = useTranslation()
  const label = t(`media.shelf.${shelf}`)
  return (
    <span
      title={t(`media.shelf.${shelf}Hint`)}
      style={{
        display: 'inline-flex',
        alignItems: 'center',
        gap: 4,
        fontSize: compact ? 10 : 11,
        padding: compact ? '0 5px' : '1px 7px',
        borderRadius: 999,
        background: 'var(--bg-card-hover)',
        color: 'var(--text-dim)',
        whiteSpace: 'nowrap',
        flexShrink: 0,
        fontFamily: 'inherit',
        fontWeight: 500,
      }}
    >
      <LuBookOpen size={compact ? 10 : 11} aria-hidden="true" />
      {label}
    </span>
  )
}
