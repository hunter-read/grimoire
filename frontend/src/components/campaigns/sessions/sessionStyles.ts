import type { CSSProperties } from 'react'

export const fieldLabel: CSSProperties = {
  display: 'block',
  fontSize: 13,
  color: 'var(--text-muted)',
  marginBottom: 5,
}

export const checkLabel: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 8,
  fontSize: 14,
  cursor: 'pointer',
}

export const quietBtn: CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 6,
  padding: '6px 12px',
  background: 'var(--bg-deep)',
  border: '1px solid var(--border)',
  borderRadius: 8,
  color: 'var(--text-dim)',
  cursor: 'pointer',
  fontSize: 13,
}

export const goldBtn: CSSProperties = {
  ...quietBtn,
  background: 'var(--gold)',
  borderColor: 'var(--gold)',
  color: 'var(--on-accent)',
  fontWeight: 600,
}

export const linkBtn: CSSProperties = {
  background: 'none',
  border: 'none',
  padding: 0,
  color: 'var(--gold)',
  cursor: 'pointer',
  fontSize: 'inherit',
}
