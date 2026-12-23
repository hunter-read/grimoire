import { useTranslation } from 'react-i18next'
import { knownLabels, LABEL_ICONS } from './campaignLabels'

interface CampaignLabelChipsProps {
  labels: readonly string[] | null | undefined
}

/** A campaign's labels, read-only. Nothing for a campaign without any. */
export default function CampaignLabelChips({ labels }: CampaignLabelChipsProps) {
  const { t } = useTranslation()
  const known = knownLabels(labels)
  if (!known.length) return null
  return (
    <ul
      role="list"
      aria-label={t('campaignLabels.title')}
      className="card-list"
      style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}
    >
      {known.map((label) => {
        const Icon = LABEL_ICONS[label]
        return (
          <li
            key={label}
            style={{
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
              fontSize: 11,
              color: 'var(--text-dim)',
              background: 'var(--bg-deep)',
              border: '1px solid var(--border)',
              borderRadius: 20,
              padding: '2px 8px',
              whiteSpace: 'nowrap',
            }}
          >
            <Icon size={11} aria-hidden="true" /> {t(`campaignLabels.${label}`)}
          </li>
        )
      })}
    </ul>
  )
}
