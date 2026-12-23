import { useTranslation } from 'react-i18next'
import type { Schema } from '../../api'
import CompendiumLicense from './CompendiumLicense'

export interface CompendiumCreditsProps {
  packs: Schema<'CompendiumPack'>[]
}

/**
 * The linked packs and the licence each is under, for the pages that list
 * entries. Their full notices are on the entries themselves, beside the content
 * they cover (`CompendiumEntryCredits`): with several packs linked, printing
 * every one here buried the page (issue #1126).
 */
export default function CompendiumCredits({ packs }: CompendiumCreditsProps) {
  const { t } = useTranslation()
  const credited = packs.filter((pack) => pack.installed && (pack.attribution || pack.license))
  if (!credited.length) return null
  return (
    <section
      aria-labelledby="compendium-credits-heading"
      style={{
        marginTop: 32,
        paddingTop: 14,
        borderTop: '1px solid var(--border)',
        fontSize: 13,
        color: 'var(--text-muted)',
      }}
    >
      <h2
        id="compendium-credits-heading"
        style={{
          margin: 0,
          fontFamily: 'inherit',
          fontSize: 14,
          fontWeight: 600,
          color: 'var(--text-dim)',
        }}
      >
        {t('compendium.credits')}
      </h2>
      <p style={{ margin: '2px 0 8px' }}>{t('compendium.creditsHint')}</p>
      <ul
        role="list"
        style={{
          listStyle: 'none',
          margin: 0,
          padding: 0,
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fill, minmax(min(100%, 300px), 1fr))',
          gap: '6px 24px',
        }}
      >
        {credited.map((pack) => (
          <li
            key={pack.pack_id}
            style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'baseline', columnGap: 8 }}
          >
            <span style={{ color: 'var(--text-dim)' }}>{pack.name}</span>
            <CompendiumLicense license={pack.license} url={pack.license_url} />
          </li>
        ))}
      </ul>
    </section>
  )
}
