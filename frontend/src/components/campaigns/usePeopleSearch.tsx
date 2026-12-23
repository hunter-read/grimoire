import { useState, type CSSProperties, type ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import SearchInput from '../library/SearchInput'

/** Above this many people a list is worth searching rather than reading. */
export const SEARCHABLE_PEOPLE = 8

/**
 * Searching a list of a campaign's people. A West Marches table can have fifty
 * of them, so every such list offers this - but only once it is long: `search`
 * is null for a short one, which then shows everybody. `searching` is whether
 * anything has been typed in it.
 */
export default function usePeopleSearch<T>(
  people: readonly T[],
  textOf: (person: T) => string,
  style?: CSSProperties
): { shown: readonly T[]; searching: boolean; search: ReactNode; noMatch: ReactNode } {
  const { t } = useTranslation()
  const [query, setQuery] = useState('')
  if (people.length <= SEARCHABLE_PEOPLE) {
    return { shown: people, searching: false, search: null, noMatch: null }
  }
  const wanted = query.trim().toLowerCase()
  const shown = wanted ? people.filter((p) => textOf(p).toLowerCase().includes(wanted)) : people
  return {
    shown,
    searching: !!wanted,
    search: (
      <SearchInput
        value={query}
        onChange={setQuery}
        placeholder={t('members.searchPeople')}
        style={{ flexShrink: 0, marginBottom: 8, ...style }}
      />
    ),
    noMatch: shown.length ? null : (
      <div role="status" style={{ fontSize: 13, color: 'var(--text-muted)', padding: '4px 0' }}>
        {t('members.noMatchingPeople')}
      </div>
    ),
  }
}

/** What a member is found by: their character's name as well as their own. */
export function memberText(member: {
  character_name?: string | null
  display_name?: string | null
  username: string
}): string {
  return `${member.character_name || ''} ${member.display_name || ''} ${member.username}`
}
