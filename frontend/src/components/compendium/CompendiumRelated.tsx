import { useTranslation } from 'react-i18next'
import type { Schema } from '../../api'
import CompendiumRelatedGroup from './CompendiumRelatedGroup'
import type { CompendiumRef } from './compendiumPaths'

export interface CompendiumRelatedProps extends CompendiumRef {
  groups: Schema<'CompendiumRelatedGroup'>[]
}

/**
 * The entries one entry is linked to, in either direction: a class's subclasses,
 * features and spells, a feature's class. Grouped by kind, each a link. An entry
 * with none shows nothing.
 */
export default function CompendiumRelated({ systemId, gameType, groups }: CompendiumRelatedProps) {
  const { t } = useTranslation()
  if (!groups.length) return null
  return (
    <section aria-label={t('compendium.related')} style={{ marginTop: 20 }}>
      {groups.map((group) => (
        <CompendiumRelatedGroup
          key={group.content_type}
          systemId={systemId}
          gameType={gameType}
          group={group}
        />
      ))}
    </section>
  )
}
