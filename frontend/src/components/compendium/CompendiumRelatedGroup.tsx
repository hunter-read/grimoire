import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import type { Schema } from '../../api'
import { ghostBtn } from '../characters/characterStyles'
import { compendiumEntryPath, type CompendiumRef } from './compendiumPaths'

// A wizard has hundreds of spells; past this many the rest wait to be asked for.
const SHOWN = 12

export interface CompendiumRelatedGroupProps extends CompendiumRef {
  group: Schema<'CompendiumRelatedGroup'>
}

/** The linked entries of one kind, such as a class's subclasses. */
export default function CompendiumRelatedGroup({
  systemId,
  gameType,
  group,
}: CompendiumRelatedGroupProps) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const entries = group.entries || []
  const label = (entries.length > 1 && group.label_plural) || group.label || group.content_type
  const shown = open ? entries : entries.slice(0, SHOWN)

  return (
    <div style={{ marginBottom: 18 }}>
      <h3 style={{ margin: '0 0 8px', fontSize: 15 }}>
        {label}
        {entries.length > 1 ? (
          <span style={{ marginLeft: 8, fontSize: 12, color: 'var(--text-muted)' }}>
            {entries.length}
          </span>
        ) : null}
      </h3>
      <ul
        role="list"
        style={{
          listStyle: 'none',
          margin: 0,
          padding: 0,
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fill, minmax(min(200px, 100%), 1fr))',
          gap: 6,
        }}
      >
        {shown.map((entry) => {
          const meta = [
            entry.display,
            entry.ruleset ? t('compendium.fromRuleset', { name: entry.ruleset_name }) : '',
          ].filter(Boolean)
          return (
            <li key={`${entry.origin}:${entry.entry_id}`}>
              <Link
                to={compendiumEntryPath(
                  { systemId, gameType },
                  entry.content_type,
                  entry.entry_id,
                  entry.origin
                )}
                style={{
                  display: 'block',
                  height: '100%',
                  boxSizing: 'border-box',
                  padding: '6px 10px',
                  border: '1px solid var(--border)',
                  borderRadius: 8,
                  background: 'var(--bg-card)',
                  color: 'var(--text)',
                  fontSize: 14,
                  overflowWrap: 'anywhere',
                  textDecoration: 'none',
                }}
              >
                {entry.name || entry.entry_id}
                {meta.length ? (
                  <span style={{ display: 'block', fontSize: 12, color: 'var(--text-muted)' }}>
                    {meta.join(' · ')}
                  </span>
                ) : null}
              </Link>
            </li>
          )
        })}
      </ul>
      {entries.length > SHOWN ? (
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          style={{ ...ghostBtn, marginTop: 8, padding: '5px 12px' }}
        >
          {open
            ? t('compendium.showFewer', { label })
            : t('compendium.showAll', { total: entries.length, label })}
        </button>
      ) : null}
    </div>
  )
}
