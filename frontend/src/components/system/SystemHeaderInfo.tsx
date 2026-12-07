import { useTranslation } from 'react-i18next'
import type { Schema } from '../../api'
import Tag from '../Tag'
import SystemSheetLinks from '../compendium/SystemSheetLinks'
import SystemDescription from './SystemDescription'
import { systemDisplayName } from '../../utils/systemDisplayName'
import { parentSystemLabel } from '../../utils/parentSystemLabel'

export interface SystemHeaderInfoProps {
  system: Schema<'SystemDetail'>
  /** The system's compendium links: undefined while loading, null if unreadable. */
  compendium: Schema<'CompendiumSummary'> | null | undefined
}

/**
 * The left of the system page's header: the name, publishers, description,
 * genres and tags, metadata line, dice/materials and character-sheet links.
 * Extracted from SystemDetailView.
 */
export default function SystemHeaderInfo({ system, compendium }: SystemHeaderInfoProps) {
  const { t } = useTranslation()

  return (
    <div style={{ flex: 1, minWidth: 0 }}>
      <h1 style={{ fontSize: 32, marginTop: 0, marginBottom: 8 }}>{systemDisplayName(system)}</h1>
      {system.publishers?.length > 0 && (
        <div style={{ fontSize: 16, color: 'var(--text-dim)', marginBottom: 8 }}>
          {t('systemDetail.publishedBy')}{' '}
          {system.publishers.map((p, i: number) => (
            <span key={i}>
              {i > 0 && ', '}
              {p.url ? (
                <a href={p.url} target="_blank" rel="noopener noreferrer">
                  {p.name}
                  <span className="sr-only"> {t('a11y.opensInNewTab')}</span>
                </a>
              ) : (
                p.name
              )}
            </span>
          ))}
        </div>
      )}
      {system.description && <SystemDescription text={system.description} />}
      {/* Genres are shown before tags per issue #202. */}
      <ul
        role="list"
        aria-label={t('a11y.genresAndTags')}
        className="card-list"
        style={{ display: 'flex', flexWrap: 'wrap', gap: 0, marginBottom: 8 }}
      >
        {(system.genres && system.genres.length
          ? system.genres
          : system.genre
            ? [system.genre]
            : []
        ).map((g) => (
          <li key={`genre-${g}`} style={{ display: 'block' }}>
            <Tag label={g} color="rgba(90, 154, 90, 0.2)" linkable={false} />
          </li>
        ))}
        {(system.tags || []).map((tag) => (
          <li key={tag} style={{ display: 'block' }}>
            <Tag label={tag} />
          </li>
        ))}
      </ul>
      {/* Parent system / family / license / year metadata line. */}
      {(parentSystemLabel(system) || system.system_family || system.license || system.year) && (
        <div
          style={{
            display: 'flex',
            flexWrap: 'wrap',
            gap: 16,
            fontSize: 13,
            color: 'var(--text-muted)',
            marginBottom: 8,
          }}
        >
          {parentSystemLabel(system) && (
            <span>
              {t('systemDetail.parentSystemLabel')}:{' '}
              <span style={{ color: 'var(--text-dim)' }}>{parentSystemLabel(system)}</span>
            </span>
          )}
          {system.system_family && (
            <span>
              {t('systemDetail.familyLabel')}:{' '}
              <span style={{ color: 'var(--text-dim)' }}>{system.system_family}</span>
            </span>
          )}
          {system.license && (
            <span>
              {t('systemDetail.licenseLabel')}:{' '}
              <span style={{ color: 'var(--text-dim)' }}>{system.license}</span>
            </span>
          )}
          {system.year && (
            <span>
              {t('systemDetail.yearLabel')}:{' '}
              <span style={{ color: 'var(--text-dim)' }}>{system.year}</span>
            </span>
          )}
        </div>
      )}
      {system.dice_materials?.length > 0 && (
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, marginBottom: 8 }}>
          {/* Dice/materials use a distinct amber border to set them apart
              from genres (green) and tags (default). */}
          {system.dice_materials.map((d) => (
            <span
              key={d}
              style={{
                fontSize: 12,
                padding: '2px 8px',
                borderRadius: 10,
                background: 'rgba(214, 178, 74, 0.10)',
                border: '1px solid var(--gold)',
                color: 'var(--gold)',
              }}
            >
              {d}
            </span>
          ))}
        </div>
      )}
      <SystemSheetLinks sheets={compendium?.sheets || []} />
    </div>
  )
}
