import { useTranslation } from 'react-i18next'
import { LuCrown } from 'react-icons/lu'

/**
 * What tells a secret shared with all of a campaign's GMs from the reader's own.
 * Drawn only: the secret itself says so to a screen reader.
 */
export default function GmsSecretMark({ block = false }: { block?: boolean }) {
  const { t } = useTranslation()
  return (
    <span
      aria-hidden="true"
      style={{
        display: block ? 'flex' : 'inline-flex',
        alignItems: 'center',
        gap: 4,
        marginRight: block ? 0 : 4,
        verticalAlign: '-0.1em',
        color: 'var(--gold)',
        fontSize: 11,
        fontWeight: 600,
      }}
    >
      <LuCrown size={12} />
      {block && t('wiki.vis_gms')}
    </span>
  )
}
