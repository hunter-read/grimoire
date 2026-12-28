import { useEffect, useState } from 'react'
import { compendium as compendiumApi, type Schema } from '../../api'

type Related = Required<Schema<'CompendiumRelatedResponse'>>

const NONE: Related = { groups: [], fields: {} }

/**
 * What one entry is linked to, and which of its fields name those entries.
 *
 * Asked for apart from the entry, as finding them reads across the whole
 * compendium. A failure is the same as having none: the entry reads the same
 * without them.
 */
export function useRelatedEntries(
  systemId: string,
  contentType: string,
  entryId: string,
  origin?: string | null
): Related {
  const [related, setRelated] = useState(NONE)

  useEffect(() => {
    let cancelled = false
    setRelated(NONE)
    compendiumApi
      .related(systemId, contentType, entryId, origin)
      .then(
        ({ groups, fields }) =>
          !cancelled && setRelated({ groups: groups || [], fields: fields || {} })
      )
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [systemId, contentType, entryId, origin])

  return related
}
