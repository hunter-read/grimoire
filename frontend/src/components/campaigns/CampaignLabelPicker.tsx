import type { CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { CAMPAIGN_LABELS, LABEL_ICONS, type CampaignLabel } from './campaignLabels'

interface CampaignLabelPickerProps {
  /** What the group of buttons is for, read out before them. */
  label: string
  selected: readonly CampaignLabel[]
  onChange: (labels: CampaignLabel[]) => void
  /** The labels on offer; all of them by default. */
  offered?: readonly CampaignLabel[]
}

/** Campaign labels as toggles: any number of them, or none. */
export default function CampaignLabelPicker({
  label: groupLabel,
  selected,
  onChange,
  offered = CAMPAIGN_LABELS,
}: CampaignLabelPickerProps) {
  const { t } = useTranslation()
  return (
    <div role="group" aria-label={groupLabel} style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
      {offered.map((label) => {
        const Icon = LABEL_ICONS[label]
        const on = selected.includes(label)
        return (
          <button
            key={label}
            type="button"
            aria-pressed={on}
            onClick={() =>
              onChange(CAMPAIGN_LABELS.filter((l) => (l === label ? !on : selected.includes(l))))
            }
            style={chip(on)}
          >
            <Icon size={13} aria-hidden="true" /> {t(`campaignLabels.${label}`)}
          </button>
        )
      })}
    </div>
  )
}

const chip = (on: boolean): CSSProperties => ({
  display: 'inline-flex',
  alignItems: 'center',
  gap: 5,
  fontSize: 12,
  padding: '5px 10px',
  borderRadius: 20,
  cursor: 'pointer',
  border: `1px solid ${on ? 'var(--gold-dim)' : 'var(--border)'}`,
  background: on ? 'color-mix(in srgb, var(--gold) 15%, transparent)' : 'var(--bg-deep)',
  color: on ? 'var(--gold)' : 'var(--text-dim)',
})
