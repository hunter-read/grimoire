import type { Schema } from '../../api'
import type { MapChoice } from './wikiMap/mapPages'

export type PagePayload = Schema<'WikiPageCreate'> & Schema<'WikiPageUpdate'>

/** Everything the page editor edits, in the shape its form holds it. */
export interface PageFields {
  title: string
  body: string
  icon: string
  iconColor: string
  /** A new map page's picture; an existing page changes its map elsewhere. */
  map: MapChoice | null
  mapName: string
  visibility: string
  parentId: string
  sharedIds: string[]
  writeIds: string[]
}

/** A stored page (or a template's unsaved one) as form fields. */
export function pageFields(
  page: Partial<Schema<'WikiPageDetailOut'>> | null | undefined,
  defaultParentId = ''
): PageFields {
  return {
    title: page?.title ?? '',
    body: page?.body ?? '',
    icon: page?.icon ?? '',
    iconColor: page?.icon_color ?? '',
    map: null,
    mapName: '',
    // "gm" (author only) is the default for everyone, not just the GM: a note
    // starts private to whoever is writing it and is opened up deliberately.
    visibility: page?.visibility ?? 'gm',
    parentId: page?.parent_id ?? defaultParentId,
    sharedIds: page?.shared_user_ids ?? [],
    writeIds: page?.shared_write_user_ids ?? [],
  }
}

// Compare two id lists as sets: order and duplicates carry no meaning in a share
// list, and treating a reorder as a change would send a needless write.
const sameIds = (a: readonly string[], b: readonly string[]) => {
  const x = new Set(a)
  const y = new Set(b)
  return x.size === y.size && [...x].every((id) => y.has(id))
}

/** The share lists only mean something on a "members" page. */
const shares = (f: PageFields) =>
  f.visibility === 'members'
    ? { sharedIds: f.sharedIds, writeIds: f.writeIds }
    : { sharedIds: [], writeIds: [] }

const mapChanged = (a: PageFields, b: PageFields) => JSON.stringify(a.map) !== JSON.stringify(b.map)

/** Whether what the page says or looks like differs: the part autosave writes. */
export const contentChanged = (a: PageFields, b: PageFields) =>
  a.title !== b.title ||
  a.body !== b.body ||
  a.icon !== b.icon ||
  a.iconColor !== b.iconColor ||
  mapChanged(a, b)

/** Whether who sees the page, or where it sits, differs: only Save writes that. */
export const settingsChanged = (a: PageFields, b: PageFields) =>
  a.visibility !== b.visibility ||
  a.parentId !== b.parentId ||
  !sameIds(shares(a).sharedIds, shares(b).sharedIds) ||
  !sameIds(shares(a).writeIds, shares(b).writeIds)

/** What Save sends. `stored` is the page as last saved; null for a new one. */
export function savePayload(
  fields: PageFields,
  stored: PageFields | null,
  { pageType, untitled }: { pageType: string; untitled: string }
): PagePayload {
  const payload: PagePayload = {
    title: fields.title.trim() || untitled,
    body: fields.body,
    icon: fields.icon,
    icon_color: fields.iconColor,
  }
  const next = shares(fields)
  if (!stored) {
    return {
      ...payload,
      ...fields.map,
      page_type: pageType,
      parent_id: fields.parentId,
      visibility: fields.visibility,
      shared_user_ids: next.sharedIds,
      shared_write_user_ids: next.writeIds,
    }
  }
  if (mapChanged(fields, stored)) Object.assign(payload, fields.map)
  // Nesting travels on change only, for the same reason as classification:
  // the server checks write access to the *destination*, so resending the
  // parent a page already sits under would refuse an edit to a child whose
  // parent the user cannot write (#386).
  if (fields.parentId !== stored.parentId) payload.parent_id = fields.parentId
  // Classification travels only when it actually changed. Resending the
  // stored values on an ordinary body edit is what locked non-authors out
  // of pages they may edit — the server refuses a *change* to visibility or
  // sharing from anyone but the author, and an unchanged resend still read
  // as an attempt (#386).
  const prev = shares(stored)
  if (fields.visibility !== stored.visibility) payload.visibility = fields.visibility
  if (!sameIds(next.sharedIds, prev.sharedIds)) payload.shared_user_ids = next.sharedIds
  if (!sameIds(next.writeIds, prev.writeIds)) payload.shared_write_user_ids = next.writeIds
  return payload
}

/**
 * What an autosave sends: the content alone. A new page is created visible to
 * its author only, whatever the form says - pressing Save is what shares it.
 */
export function autosavePayload(
  fields: PageFields,
  stored: PageFields | null,
  opts: { pageType: string; untitled: string }
): PagePayload {
  if (!stored) {
    const unshared = { ...fields, visibility: 'gm' }
    return { ...savePayload(unshared, null, opts), autosave: true }
  }
  const payload: PagePayload = { autosave: true }
  if (fields.title !== stored.title) payload.title = fields.title.trim() || opts.untitled
  if (fields.icon !== stored.icon) payload.icon = fields.icon
  if (fields.iconColor !== stored.iconColor) payload.icon_color = fields.iconColor
  if (mapChanged(fields, stored)) Object.assign(payload, fields.map)
  if (fields.body !== stored.body) {
    payload.body = fields.body
    payload.base_body = stored.body
  }
  return payload
}
