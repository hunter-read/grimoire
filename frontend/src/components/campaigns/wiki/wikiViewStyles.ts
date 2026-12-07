import type { CSSProperties } from 'react'
import { ghostBtn } from '../wikiShared'

// The standard button the rest of the app uses (ghostBtn), widened to fill the
// sidebar column. Replaces the dashed placeholder style these controls carried,
// which read as an empty drop target rather than an action (issue #289).
export const sidebarBtn: CSSProperties = {
  ...ghostBtn,
  display: 'flex',
  width: '100%',
  justifyContent: 'center',
  padding: '6px 10px',
  fontSize: 12,
}

// A filter toggle under the search box. Reads as pressed (gold) when active,
// matching the toolbar toggles elsewhere in the app.
export const filterChip = (active: boolean): CSSProperties => ({
  display: 'inline-flex',
  alignItems: 'center',
  gap: 5,
  flex: 1,
  justifyContent: 'center',
  padding: '5px 8px',
  background: active ? 'var(--bg-card)' : 'var(--bg-deep)',
  border: `1px solid ${active ? 'var(--gold)' : 'var(--border)'}`,
  borderRadius: 8,
  color: active ? 'var(--gold)' : 'var(--text-dim)',
  cursor: 'pointer',
  fontSize: 12,
})

export const mobileBackBtn: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 5,
  flexShrink: 0,
  padding: '7px 12px',
  background: 'var(--bg-card)',
  border: '1px solid var(--border)',
  borderRadius: 8,
  color: 'var(--text-dim)',
  cursor: 'pointer',
  fontSize: 13,
}

// The page tree's lists: plain stacks of rows, with no bullets or indent of
// their own (each row indents itself by depth).
export const treeList: CSSProperties = {
  listStyle: 'none',
  margin: 0,
  padding: 0,
  display: 'flex',
  flexDirection: 'column',
  gap: 2,
}
