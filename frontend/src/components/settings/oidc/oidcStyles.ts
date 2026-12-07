import type { CSSProperties } from 'react'

// A labelled block of related fields, a step below the setting's own h3, in
// the body face rather than the display one.
export const subheadingStyle: CSSProperties = {
  fontFamily: "'Alegreya Sans', sans-serif",
  fontSize: 15,
  fontWeight: 700,
  letterSpacing: 0,
  color: 'var(--text-dim)',
  margin: '0 0 10px',
}

export const fieldLabelStyle: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 8,
  fontSize: 13,
  color: 'var(--text-dim)',
  marginBottom: 5,
}

export const lockedTagStyle: CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 4,
  fontSize: 11,
  fontWeight: 500,
  letterSpacing: '0.04em',
  padding: '1px 6px',
  borderRadius: 4,
  background: 'rgba(180, 160, 100, 0.12)',
  color: 'var(--gold-dim)',
  border: '1px solid rgba(180, 160, 100, 0.4)',
}

export const selectStyle: CSSProperties = {
  background: 'var(--bg-input)',
  border: '1px solid var(--border-control)',
  color: 'var(--text)',
  borderRadius: 6,
  padding: '7px 10px',
  fontSize: 13,
  width: '100%',
  maxWidth: 320,
}

export const primaryBtnStyle: CSSProperties = {
  padding: '7px 14px',
  borderRadius: 6,
  fontSize: 13,
  fontWeight: 500,
  background: 'var(--gold-dim)',
  color: 'var(--bg-deep)',
  border: '1px solid var(--gold-dim)',
  cursor: 'pointer',
}

export const dangerBtnStyle: CSSProperties = {
  padding: '7px 14px',
  borderRadius: 6,
  fontSize: 13,
  background: 'rgba(180,60,60,0.12)',
  border: '1px solid rgba(180,60,60,0.4)',
  color: 'var(--danger)',
  cursor: 'pointer',
}
