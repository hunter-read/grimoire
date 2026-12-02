import { useTranslation } from 'react-i18next'
import { Link } from 'react-router-dom'
import MetaRow from '../MetaRow'
import ShelfBadge from './ShelfBadge'
import { shelfOf } from './mediaConfig'

interface Props {
  relativePath: string | null | undefined
  systemId?: string | null
}

/**
 * A detail sidebar row for a gallery item read from a book folder (issue
 * #1008): where it lives, and a link to the shelf that holds it. Renders
 * nothing for an item in the gallery's own folder.
 */
export default function ShelfLocationRow({ relativePath, systemId }: Props) {
  const { t } = useTranslation()
  const shelf = shelfOf(relativePath)
  if (!shelf) return null
  return (
    <MetaRow
      label={t('media.shelf.label')}
      value={
        <span style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8 }}>
          <ShelfBadge shelf={shelf} />
          {systemId && (
            <Link to={`/library/system/${systemId}`} style={{ fontSize: 14 }}>
              {t('media.shelf.open')}
            </Link>
          )}
        </span>
      }
    />
  )
}
