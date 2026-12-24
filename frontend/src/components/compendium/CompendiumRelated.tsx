import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { compendium as compendiumApi, type Schema } from '../../api'
import CompendiumRelatedGroup from './CompendiumRelatedGroup'
import type { CompendiumRef } from './compendiumPaths'

export interface CompendiumRelatedProps extends CompendiumRef {
  contentType: string
  entryId: string
  origin?: string | null
}

/**
 * The entries one entry is linked to, in either direction: a class's subclasses,
 * features and spells, a feature's class. Grouped by kind, each a link.
 *
 * Asked for after the entry itself, as finding them reads across the whole
 * compendium. An entry with none shows nothing, and neither does a failure: the
 * entry reads the same without them.
 */
export default function CompendiumRelated({
  systemId,
  gameType,
  contentType,
  entryId,
  origin,
}: CompendiumRelatedProps) {
  const { t } = useTranslation()
  const [groups, setGroups] = useState<Schema<'CompendiumRelatedGroup'>[]>([])

  useEffect(() => {
    let cancelled = false
    setGroups([])
    compendiumApi
      .related(systemId, contentType, entryId, origin)
      .then((result) => !cancelled && setGroups(result.groups || []))
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [systemId, contentType, entryId, origin])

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
