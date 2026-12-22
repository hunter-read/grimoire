import type { CSSProperties } from 'react'

/** Shared look for the connector dialogs and settings. */
export const labelStyle: CSSProperties = {
  display: 'block',
  fontSize: 13,
  color: 'var(--text-dim)',
  marginBottom: 5,
}

export const inputStyle: CSSProperties = {
  background: 'var(--bg-input)',
  border: '1px solid var(--border-control)',
  color: 'var(--text)',
  borderRadius: 6,
  padding: '6px 10px',
  fontSize: 13,
  width: '100%',
  boxSizing: 'border-box',
}

export const hintStyle: CSSProperties = {
  fontSize: 12,
  color: 'var(--text-dim)',
  marginTop: 6,
  lineHeight: 1.5,
}

export const errorStyle: CSSProperties = {
  fontSize: 13,
  color: 'var(--danger)',
  marginTop: 8,
  lineHeight: 1.5,
}

export function buttonStyle(primary: boolean, busy = false): CSSProperties {
  return {
    display: 'inline-flex',
    alignItems: 'center',
    gap: 6,
    padding: '7px 14px',
    borderRadius: 6,
    fontSize: 13,
    fontWeight: 500,
    border: primary ? 'none' : '1px solid var(--border-control)',
    background: primary ? 'var(--gold-dim)' : 'transparent',
    color: primary ? 'var(--bg-deep)' : 'var(--text)',
    cursor: busy ? 'default' : 'pointer',
    opacity: busy ? 0.6 : 1,
  }
}

/** A heading inside a connector card: "This server's CozyVTT", "Your own servers". */
export const subheadingStyle: CSSProperties = {
  margin: 0,
  fontSize: 13,
  fontWeight: 600,
  color: 'var(--text)',
}

/** One saved connection, or a form, inside a connector card. */
export const panelStyle: CSSProperties = {
  border: '1px solid var(--border)',
  borderRadius: 6,
  padding: 12,
  display: 'flex',
  flexDirection: 'column',
  gap: 10,
}
