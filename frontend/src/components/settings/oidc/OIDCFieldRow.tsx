import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'
import { LuLock } from 'react-icons/lu'
import Spinner from '../../Spinner'
import OIDCSavedTick from './OIDCSavedTick'
import { describedBy } from './oidcSettings'
import { fieldLabelStyle, lockedTagStyle } from './oidcStyles'
import type { OIDCForm } from './useOIDCSettings'

interface OIDCFieldRowProps {
  form: OIDCForm
  /** The settings key the field edits; also its input id. */
  name: string
  label: string
  hint?: ReactNode
  type?: string
  placeholder?: string
}

/** A text setting that saves when it loses focus (or on Enter). */
export default function OIDCFieldRow({
  form,
  name: key,
  label,
  hint,
  type = 'text',
  placeholder = '',
}: OIDCFieldRowProps) {
  const { t } = useTranslation()
  const { isLocked, savingField, savedField, text, setDraft, handleStringBlur } = form
  const locked = isLocked(key)
  return (
    <div style={{ marginBottom: 14 }}>
      {/* The input is named by the label text alone (aria-labelledby): the
          label also holds the saving spinner and "Saved" status, which would
          otherwise be read as part of the field's name. */}
      <label htmlFor={key} style={fieldLabelStyle}>
        <span id={`${key}-label`}>{label}</span>
        {locked && (
          <span
            id={`${key}-locked`}
            style={lockedTagStyle}
            title={t('authSettings.oidc.envLockedTitle')}
          >
            <LuLock size={10} /> {t('authSettings.oidc.envLocked')}
          </span>
        )}
        {savingField === key && <Spinner size={12} />}
        <OIDCSavedTick name={key} savedField={savedField} size={13} />
      </label>
      <input
        id={key}
        type={type}
        aria-labelledby={`${key}-label`}
        aria-describedby={describedBy(key, locked, !!hint)}
        autoComplete="off"
        spellCheck={false}
        value={text(key)}
        onChange={(e) => setDraft((d) => ({ ...d, [key]: e.target.value }))}
        onBlur={() => handleStringBlur(key)}
        onKeyDown={(e) => {
          if (e.key === 'Enter') {
            e.preventDefault()
            e.currentTarget.blur()
          }
        }}
        disabled={locked}
        placeholder={placeholder}
        style={{
          width: '100%',
          fontSize: 13,
          padding: '7px 10px',
          boxSizing: 'border-box',
          background: locked ? 'var(--bg-deep)' : 'var(--bg-input)',
          color: locked ? 'var(--text-muted)' : 'var(--text)',
          cursor: locked ? 'not-allowed' : 'text',
        }}
      />
      {hint && (
        <div
          id={`${key}-hint`}
          style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 4, lineHeight: 1.4 }}
        >
          {hint}
        </div>
      )}
    </div>
  )
}
