import { useTranslation } from 'react-i18next'
import { LuExternalLink } from 'react-icons/lu'

export interface CompendiumLicenseProps {
  license?: string
  url?: string
}

/** The licence some compendium content is under, linked to its text if known. */
export default function CompendiumLicense({ license, url }: CompendiumLicenseProps) {
  const { t } = useTranslation()
  if (!license) return <span>{t('compendium.noLicense')}</span>
  if (!url) return <span style={{ fontWeight: 600 }}>{license}</span>
  return (
    <a href={url} target="_blank" rel="noopener noreferrer" style={{ fontWeight: 600 }}>
      {license}
      <LuExternalLink size={10} style={{ marginLeft: 3 }} aria-hidden="true" />
      <span className="sr-only"> {t('a11y.opensInNewTab')}</span>
    </a>
  )
}
