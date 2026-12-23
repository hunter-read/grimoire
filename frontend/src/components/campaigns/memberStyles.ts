import type { CSSProperties } from 'react'

// Shared styles for the campaign member row, invite panel, and sheet dialogs.

export const STATUS_COLORS: Record<string, string> = {
  accepted: 'var(--success)',
  invited: 'var(--gold)',
  declined: 'var(--danger)',
}

/** "GM" and "Owner" beside a name. */
export const gmBadge: CSSProperties = {
  fontSize: 11,
  color: 'var(--gold)',
  fontWeight: 600,
  background: 'var(--bg-deep)',
  border: '1px solid var(--gold-dim)',
  borderRadius: 10,
  padding: '1px 6px',
  letterSpacing: '0.04em',
}

export const sheetActionBtn: CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 4,
  background: 'none',
  border: 'none',
  cursor: 'pointer',
  color: 'var(--text-muted)',
  padding: 0,
  fontSize: 12,
}

// `color` defaults rather than being required: several call sites invoke this
// bare, which used to yield `color: undefined` and a black-on-dark button.
export const smallBtn = (color = 'var(--text-dim)'): CSSProperties => ({
  background: 'var(--bg-deep)',
  border: `1px solid var(--border)`,
  borderRadius: 6,
  color,
  padding: '5px',
  cursor: 'pointer',
  display: 'flex',
  alignItems: 'center',
})
