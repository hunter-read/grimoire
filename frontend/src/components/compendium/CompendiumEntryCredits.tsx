import { useTranslation } from 'react-i18next'
import type { Schema } from '../../api'
import CompendiumLicense from './CompendiumLicense'

export interface CompendiumEntryCreditsProps {
  credits: Schema<'CompendiumCredit'>[]
}

/**
 * The credits one entry must be shown under, at the foot of its page.
 *
 * Open game licences such as ORC and CC BY 4.0 require their notice with the
 * content, in the exact words given, so each is rendered verbatim and in full.
 */
export default function CompendiumEntryCredits({ credits }: CompendiumEntryCreditsProps) {
  const { t } = useTranslation()
  if (!credits.length) return null
  return (
    <section
      aria-label={t('compendium.credits')}
      style={{
        marginTop: 24,
        paddingTop: 14,
        borderTop: '1px solid var(--border)',
        display: 'grid',
        gap: 12,
        color: 'var(--text-muted)',
      }}
    >
      {credits.map((credit, index) => (
        <div key={index}>
          <div style={{ display: 'flex', flexWrap: 'wrap', columnGap: 10, fontSize: 13 }}>
            <span style={{ color: 'var(--text-dim)', fontWeight: 600 }}>
              {t('compendium.creditFrom', { name: credit.name })}
            </span>
            <CompendiumLicense license={credit.license} url={credit.license_url} />
          </div>
          {credit.attribution ? (
            <p
              style={{
                margin: '4px 0 0',
                maxWidth: '78ch',
                fontSize: 12,
                whiteSpace: 'pre-line',
                overflowWrap: 'anywhere',
              }}
            >
              {credit.attribution}
            </p>
          ) : null}
        </div>
      ))}
    </section>
  )
}
