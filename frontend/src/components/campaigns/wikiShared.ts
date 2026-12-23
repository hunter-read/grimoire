import type { CSSProperties } from 'react'
import type { IconType } from 'react-icons'
import { LuCrown, LuShield, LuUsers, LuLock } from 'react-icons/lu'
import type { Schema } from '../../api'
import { shouldAutoCollapse } from '../../utils/autoCollapse'

/** The fields of a wiki page the tree helpers below look at. */
interface TreePage {
  id: string
  parent_id?: string | null
}

// Return the ids of `pageId` and all its descendants, so a parent picker can
// exclude them (a page may not nest under itself or its own subtree).
export function descendantIds(pageId: string, pages: readonly TreePage[]): Set<string> {
  const childrenOf: Record<string, TreePage[]> = {}
  // A top-level page files under the key "null"/"undefined", which no page id matches.
  for (const p of pages) (childrenOf[String(p.parent_id)] ||= []).push(p)
  const out = new Set([pageId])
  const stack = [pageId]
  while (stack.length) {
    for (const child of childrenOf[stack.pop()!] || []) {
      if (!out.has(child.id)) {
        out.add(child.id)
        stack.push(child.id)
      }
    }
  }
  return out
}

// The parent pages a long wiki's tree starts with collapsed: every page with
// children, except the ancestors of the open note (`selectedId`) so it is still
// on screen. Empty for a short wiki, or one with a single top-level page.
export function defaultCollapsedParents(
  pages: readonly TreePage[] | null | undefined,
  selectedId?: string | null
): Set<string> {
  if (!pages) return new Set()
  const byId = new Map(pages.map((p) => [p.id, p]))
  const roots = pages.filter((p) => !p.parent_id || !byId.has(p.parent_id))
  if (!shouldAutoCollapse(pages.length, roots.length)) return new Set()
  const collapsed = new Set(pages.filter((p) => p.parent_id).map((p) => p.parent_id!))
  // Stops at the root, or on revisiting an ancestor if the data has a cycle.
  for (let p = byId.get(selectedId!); p?.parent_id; p = byId.get(p.parent_id)) {
    if (!collapsed.delete(p.parent_id)) break
  }
  return collapsed
}

// Visibility colour coding: author-only and GMs-only are the app's red, Private uses the same
// gold as default icons, and Public is plain white/foreground.
export type VisLevel = 'gm' | 'gms' | 'group' | 'members'

export interface VisMeta {
  Icon: IconType
  color: string
  key: VisLevel
}

export const VIS_META: Record<VisLevel, VisMeta> = {
  gm: { Icon: LuShield, color: 'var(--red)', key: 'gm' },
  gms: { Icon: LuCrown, color: 'var(--red)', key: 'gms' },
  group: { Icon: LuUsers, color: 'var(--text)', key: 'group' },
  members: { Icon: LuLock, color: 'var(--gold)', key: 'members' },
}

/** What the wording and choice of levels depends on: the campaign, as its viewer sees it. */
export type VisCampaign = Pick<Schema<'CampaignOut'>, 'viewer_is_gm' | 'gms'>

/**
 * The levels somebody can give a page of theirs. "gms" is every GM of the
 * campaign, so it is left out for the only one there is - unless the page
 * already has it, from when there were more.
 */
export function visOptions(campaign: VisCampaign, current?: string | null): VisLevel[] {
  const withGms = !campaign.viewer_is_gm || campaign.gms.length > 1 || current === 'gms'
  return withGms ? ['gm', 'gms', 'group', 'members'] : ['gm', 'group', 'members']
}

/**
 * The i18n key for a level's label. Only its author ever sees an author-only
 * page, so "gm" is worded for the viewer: "GM only" for a campaign's one GM, and
 * "Self only" for a player or for one GM of several. "gms" is "Me and the GM" to
 * a player whose campaign has just the one.
 */
export function visLabelKey(level: string, campaign: VisCampaign): string {
  const severalGms = campaign.gms.length > 1
  if (level === 'gm') return campaign.viewer_is_gm && !severalGms ? 'wiki.vis_gm' : 'wiki.vis_self'
  if (level === 'gms' && !campaign.viewer_is_gm && !severalGms) return 'wiki.vis_me_and_gm'
  return `wiki.vis_${level}`
}

export function badgeStyle(meta: Pick<VisMeta, 'color'>, interactive?: boolean): CSSProperties {
  return {
    display: 'inline-flex',
    alignItems: 'center',
    gap: 4,
    fontSize: 11,
    color: meta.color,
    background: 'transparent',
    border: `1px solid var(--border)`,
    borderRadius: 12,
    padding: '1px 8px',
    cursor: interactive ? 'pointer' : 'default',
    font: 'inherit',
    lineHeight: 1.6,
  }
}

export const POPOVER_WIDTH = 220

// VisibilityEditor's popover also carries the per-member share table (name plus
// a Read and a Write column), which needs more room than the bare level menu
// RowVisibilityControl shows.
export const SHARE_POPOVER_WIDTH = 300

// ----- Wiki editor / toolbar styles (shared by WikiView and PageEditor) -----

export const toolbarBtn: CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 5,
  padding: '5px 10px',
  background: 'var(--bg-deep)',
  border: '1px solid var(--border)',
  borderRadius: 8,
  color: 'var(--text-dim)',
  cursor: 'pointer',
  fontSize: 12,
}
export const toolbarBtnActive: CSSProperties = {
  background: 'var(--bg-card)',
  borderColor: 'var(--gold)',
  color: 'var(--gold)',
}
export const toolbarGroup: CSSProperties = {
  display: 'inline-flex',
  gap: 2,
  padding: 2,
  background: 'var(--bg-deep)',
  border: '1px solid var(--border)',
  borderRadius: 8,
}
export const iconBtn: CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  justifyContent: 'center',
  width: 28,
  height: 26,
  background: 'transparent',
  border: 'none',
  borderRadius: 6,
  color: 'var(--text-dim)',
  cursor: 'pointer',
}
export const toolbarControl: CSSProperties = {
  appearance: 'auto',
  fontSize: 12,
  padding: '5px 8px',
  background: 'var(--bg-deep)',
  border: '1px solid var(--border)',
  borderRadius: 8,
  color: 'var(--text)',
}
export const paneLabel: CSSProperties = {
  fontSize: 11,
  textTransform: 'uppercase',
  letterSpacing: '0.06em',
  color: 'var(--text-muted)',
  fontWeight: 600,
  marginBottom: 6,
}
export const ghostBtn: CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 5,
  padding: '7px 12px',
  background: 'var(--bg-card)',
  border: '1px solid var(--border)',
  borderRadius: 8,
  color: 'var(--text-dim)',
  cursor: 'pointer',
  fontSize: 13,
}
export const goldBtn: CSSProperties = {
  display: 'inline-flex',
  alignItems: 'center',
  gap: 6,
  padding: '8px 14px',
  background: 'var(--gold)',
  border: 'none',
  borderRadius: 8,
  color: 'var(--on-accent)',
  cursor: 'pointer',
  fontSize: 13,
  fontWeight: 600,
}
