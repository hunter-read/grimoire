import type { CSSProperties } from 'react'

/** The buttons on the pages that ask before letting an app in. */
export const consentButtonStyle = (primary: boolean, busy: boolean): CSSProperties => ({
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
  gap: 8,
  flex: '1 1 140px',
  padding: '10px 16px',
  borderRadius: 6,
  fontSize: 14,
  fontWeight: 600,
  cursor: busy ? 'default' : 'pointer',
  opacity: busy ? 0.7 : 1,
  background: primary ? 'var(--gold-dim)' : 'var(--bg-card)',
  color: primary ? 'var(--bg-deep)' : 'var(--text)',
  border: `1px solid ${primary ? 'var(--gold-dim)' : 'var(--border)'}`,
})
