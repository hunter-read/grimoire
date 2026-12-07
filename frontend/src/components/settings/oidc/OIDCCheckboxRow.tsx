import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { LuLock } from 'react-icons/lu'
import Spinner from '../../Spinner'
import OIDCSavedTick from './OIDCSavedTick'
import { describedBy } from './oidcSettings'
import { lockedTagStyle } from './oidcStyles'
import type { OIDCForm } from './useOIDCSettings'

interface OIDCCheckboxRowProps {
  form: OIDCForm
  /** The settings key the box toggles. */
  name: string
  label: string
  hint?: ReactNode
}

/** An on/off setting that saves as soon as it is toggled. */
export default function OIDCCheckboxRow({ form, name: key, label, hint }: OIDCCheckboxRowProps) {
  const { t } = useTranslation()
  const { isLocked, draft, savingField, savedField, handleBoolToggle } = form
  const locked = isLocked(key)
  return (
    <div style={{ marginBottom: 14 }}>
      <label
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 10,
          cursor: locked ? 'not-allowed' : 'pointer',
          opacity: locked ? 0.7 : 1,
          width: 'fit-content',
        }}
      >
        <input
          type="checkbox"
          checked={!!draft[key]}
          onChange={() => handleBoolToggle(key)}
          // Disabled only when locked. Disabling it while it saves would drop
          // focus from the box just toggled; aria-disabled says it is busy.
          disabled={locked}
          aria-disabled={savingField === key || undefined}
          aria-labelledby={`${key}-label`}
          aria-describedby={describedBy(key, locked, !!hint)}
          style={{
            width: 16,
            height: 16,
            accentColor: 'var(--gold)',
            cursor: locked ? 'not-allowed' : 'pointer',
          }}
        />
        <span id={`${key}-label`} style={{ fontSize: 14 }}>
          {label}
        </span>
        {locked && (
          <span id={`${key}-locked`} style={lockedTagStyle}>
            <LuLock size={10} /> {t('authSettings.oidc.envLocked')}
          </span>
        )}
        {savingField === key && <Spinner size={13} />}
        <OIDCSavedTick name={key} savedField={savedField} size={14} />
      </label>
      {hint && (
        <div
          id={`${key}-hint`}
          style={{
            fontSize: 12,
            color: 'var(--text-muted)',
            marginTop: 4,
            lineHeight: 1.5,
            marginLeft: 26,
          }}
        >
          {hint}
        </div>
      )}
    </div>
  )
}
