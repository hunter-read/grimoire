import { useTranslation } from 'react-i18next'
import { VIS_META, badgeStyle, visLabelKey, type VisCampaign, type VisLevel } from './wikiShared'

interface VisibilityBadgeProps {
  visibility?: string | null
  campaign: VisCampaign
}

/** Read-only pill showing a wiki page's visibility level. */
export default function VisibilityBadge({ visibility, campaign }: VisibilityBadgeProps) {
  const { t } = useTranslation()
  const meta = VIS_META[visibility as VisLevel] || VIS_META.gm
  const { Icon } = meta
  return (
    <span style={badgeStyle(meta, false)}>
      <Icon size={11} /> {t(visLabelKey(meta.key, campaign))}
    </span>
  )
}
