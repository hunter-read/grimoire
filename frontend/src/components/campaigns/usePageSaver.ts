import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { campaigns, type ApiError, type Schema } from '../../api'
import { getAccessToken } from '../../api/accessToken'
import { useAuth } from '../../context/AuthContext'
import { clearDraft, draftKey, holdDraft, newDraftSlot, writeDraft } from '../../utils/noteDrafts'
import {
  autosavePayload,
  contentChanged,
  pageFields,
  savePayload,
  settingsChanged,
  type PageFields,
} from './pageFields'

/** How long typing has to pause before the page is saved. */
export const AUTOSAVE_MS = 2000
/** How long a failed autosave waits before trying again. */
export const RETRY_MS = 15000

type PageDetail = Schema<'WikiPageDetailOut'>

/** An unsaved edit as kept in the browser. */
export interface NoteDraft {
  fields: PageFields
  pageType: string
  savedAt: number
  /** The stored page's `updated_at` when the edit was made. */
  updatedAt: string | null
}

/** A draft read back, and the key it is kept under. */
export type FoundDraft = NoteDraft & { key: string }

const draftOf = (fields: PageFields, pageType: string, updatedAt: string | null): NoteDraft => ({
  fields,
  pageType,
  savedAt: Date.now(),
  updatedAt,
})

/** What was just written, for the page list and the open page to show. */
export interface StoredPage {
  id: string
  changes: Partial<PageDetail>
  /** The page didn't exist before this. */
  created: boolean
  /** The editor is still open on it. */
  open: boolean
}

/**
 * `conflict`: the page's text was changed somewhere else. `shared`: it was
 * opened up to other people somewhere else. Both leave the rest to Save.
 */
export type SaveState = 'idle' | 'saving' | 'saved' | 'failed' | 'conflict' | 'shared'

interface Options {
  campaign: Schema<'CampaignOut'>
  /** The page as it was opened: without an id, a new page. */
  page: Partial<PageDetail> | null
  /** Where the restored draft of a new page is kept, to carry on in it. */
  restoredKey?: string
  defaultParentId?: string
  pageType: string
  fields: PageFields
  allPages: Schema<'WikiPageListItem'>[]
  /** Hold autosave back, e.g. while the title is half typed. */
  held: boolean
  /** The page as saved elsewhere since it was opened, if it was. */
  newer?: PageDetail | null
  onStored?: (stored: StoredPage) => void
}

interface Stored {
  id: string | null
  fields: PageFields
  updatedAt: string | null
}

/**
 * Saving for the page editor (issue #1046): autosave, the draft kept in the
 * browser, and undoing both when the edit is discarded.
 *
 * Only a page nobody else can see is autosaved. On a shared one saving is
 * publishing, so its text waits for Save - otherwise players would read the
 * GM's half-written sentences, or a secret before it is wrapped in ||pipes||.
 * Until then the draft is what keeps it.
 */
export default function usePageSaver({
  campaign,
  page,
  restoredKey,
  defaultParentId,
  pageType,
  fields,
  allPages,
  held,
  newer,
  onStored,
}: Options) {
  const { t } = useTranslation()
  const userId = useAuth()?.user?.id
  const [stored, setStored] = useState<Stored>(() => ({
    id: page?.id ?? null,
    fields: pageFields(page, defaultParentId),
    updatedAt: page?.updated_at ?? null,
  }))
  const [state, setState] = useState<SaveState>('idle')
  const [error, setError] = useState<string | null>(null)

  // What discarding goes back to: the page as opened, or as last saved by hand.
  const discardTo = useRef(stored)
  // `stored` for code that outlives the render it started in.
  const storedRef = useRef(stored)
  const keep = (next: Stored) => {
    storedRef.current = next
    setStored(next)
  }

  // The list is refetched when a page is reclassified from the sidebar, so it
  // knows before this form does that others can now read the page.
  const listed = allPages.find((p) => p.id === stored.id)?.visibility
  const isPrivate =
    !campaign.is_gm_campaign ||
    stored.id === null ||
    (stored.fields.visibility === 'gm' && (listed ?? 'gm') === 'gm')

  const contentDirty = contentChanged(fields, stored.fields)
  const dirty = contentDirty || settingsChanged(fields, stored.fields)
  // A new page with nothing in it yet isn't worth creating.
  const hasContent = stored.id !== null || !!(fields.title.trim() || fields.body.trim())
  const stopped = state === 'conflict' || state === 'shared'
  const canAutosave = isPrivate && contentDirty && hasContent && !stopped

  const latest = useRef({ fields, canAutosave, onStored })
  latest.current = { fields, canAutosave, onStored }
  const mounted = useRef(true)
  // Set once the edit is given up, so nothing saves it after all.
  const discarded = useRef(false)
  // What the last failed save tried to write.
  const failedOn = useRef<PageFields | null>(null)
  const [newKey] = useState(
    () => restoredKey ?? draftKey(userId, campaign.id, null) + newDraftSlot()
  )
  const keyOf = (id: string | null) => (id ? draftKey(userId, campaign.id, id) : newKey)

  // Saves run one after another, so pressing Save during an autosave that is
  // creating the page updates that page rather than creating a second one.
  const queue = useRef<Promise<unknown>>(Promise.resolve())

  const store = useCallback(
    (auto: boolean): Promise<{ id: string } | null> => {
      const run = async () => {
        const { fields: now, canAutosave: allowed } = latest.current
        const before = storedRef.current
        if (auto && (discarded.current || !allowed || !contentChanged(now, before.fields)))
          return null
        setState('saving')
        const opts = { pageType, untitled: t('wiki.untitled') }
        const payload = (auto ? autosavePayload : savePayload)(
          now,
          before.id ? before.fields : null,
          opts
        )
        try {
          const result = before.id
            ? await campaigns.updateWikiPage(campaign.id, before.id, payload)
            : await campaigns.createWikiPage(campaign.id, payload)
          const { title, body, icon, iconColor, map, mapName, parentId } = now
          let saved = now
          if (auto) {
            saved = { ...before.fields, title, body, icon, iconColor, map, mapName }
            if (!before.id) {
              saved.parentId = parentId
              // A personal campaign has no levels to differ by.
              saved.visibility = campaign.is_gm_campaign ? 'gm' : now.visibility
            }
          }
          const next = { id: result.id, fields: saved, updatedAt: result.updated_at ?? null }
          keep(next)
          if (!auto) discardTo.current = next
          setError(null)
          setState('saved')
          // The draft is done with, unless more was typed in the meantime.
          const rest = latest.current.fields
          if (!contentChanged(rest, saved) && !settingsChanged(rest, saved))
            clearDraft(keyOf(result.id))
          else if (!before.id) writeDraft(keyOf(result.id), draftOf(rest, pageType, next.updatedAt))
          if (!before.id) clearDraft(newKey)
          const changes = { ...payload }
          // Not fields of the page as it is read back.
          for (const k of ['base_body', 'autosave', 'map_id', 'map_file_id'] as const)
            delete changes[k]
          latest.current.onStored?.({
            id: result.id,
            changes: { ...changes, updated_at: next.updatedAt } as Partial<PageDetail>,
            created: !before.id,
            open: mounted.current,
          })
          return result
        } catch (e) {
          const status = auto ? (e as ApiError).status : undefined
          if (status === 412) setState('conflict')
          else if (status === 409) setState('shared')
          else {
            failedOn.current = now
            setState('failed')
            setError((e as Error).message)
          }
          throw e
        }
      }
      const result = queue.current.then(run)
      queue.current = result.catch(() => {})
      return result
    },
    // Everything that changes while the editor is open is read through refs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [campaign.id, pageType, userId]
  )

  // Changed somewhere else while it is open here: say so now, rather than when a
  // save is refused. Asked after any save still out, which may be the change.
  useEffect(() => {
    if (!newer) return
    void queue.current.then(() => {
      const { id, fields: ours, updatedAt } = storedRef.current
      if (!mounted.current || newer.id !== id) return
      // Read before our own last save landed, or that very save.
      if (updatedAt && newer.updated_at && newer.updated_at <= updatedAt) return
      const theirs = { ...pageFields(newer), map: ours.map }
      const title = ours.title.trim() || t('wiki.untitled')
      if (contentChanged(theirs, { ...ours, title })) setState('conflict')
    })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [newer])

  // Autosave once typing pauses.
  useEffect(() => {
    if (!canAutosave || held || state === 'saving') return
    const timer = setTimeout(
      () => void store(true).catch(() => {}),
      // Typing on after a failure tries again at the next pause, as usual.
      state === 'failed' && failedOn.current === fields ? RETRY_MS : AUTOSAVE_MS
    )
    return () => clearTimeout(timer)
  }, [fields, canAutosave, held, state, store])

  // Moving to another page closes the editor, perhaps before that pause.
  useEffect(() => {
    mounted.current = true
    return () => {
      mounted.current = false
      // Signing out closes it too, with nobody left to save it as.
      if (getAccessToken()) void store(true).catch(() => {})
    }
  }, [store])

  const key = keyOf(stored.id)
  // After the effect above, so the last save it starts is in the queue by the
  // time this waits for it.
  useEffect(() => {
    const release = holdDraft(key)
    return () => void queue.current.then(release)
  }, [key])

  // Keep the browser's copy in step with what isn't saved.
  const wrote = useRef(false)
  const [draftKept, setDraftKept] = useState(false)
  useEffect(() => {
    if (dirty) {
      wrote.current = true
      setDraftKept(writeDraft(key, draftOf(fields, pageType, stored.updatedAt)))
    } else if (wrote.current) {
      wrote.current = false
      clearDraft(key)
    }
  }, [fields, dirty, key, pageType, stored.updatedAt])

  /**
   * Put the page back as it was before this edit, autosaves included. Resolves
   * to the id of the page when that meant deleting a new one, and rejects when
   * the server couldn't be told.
   */
  const discard = async (): Promise<string | null> => {
    discarded.current = true
    await queue.current
    const now = storedRef.current
    const back = discardTo.current
    try {
      if (now.id && !back.id) {
        await campaigns.deleteWikiPage(campaign.id, now.id)
      } else if (now.id && contentChanged(now.fields, back.fields)) {
        const changes = {
          title: back.fields.title,
          body: back.fields.body,
          icon: back.fields.icon,
          icon_color: back.fields.iconColor,
        }
        await campaigns.updateWikiPage(campaign.id, now.id, {
          ...changes,
          base_body: now.fields.body,
        })
        onStored?.({ id: now.id, changes, created: false, open: false })
      }
    } catch (e) {
      // Changed or deleted somewhere else since: that version stands.
      if (![404, 412].includes((e as ApiError).status ?? 0)) {
        discarded.current = false
        setError((e as Error).message)
        throw e
      }
    }
    clearDraft(keyOf(null))
    clearDraft(keyOf(now.id))
    return now.id && !back.id ? now.id : null
  }

  return {
    pageId: stored.id,
    state,
    error,
    dirty,
    draftKept,
    /** Whether what is unsaved now will be saved without pressing Save. */
    savesItself: canAutosave && !settingsChanged(fields, stored.fields) && state !== 'failed',
    /** Whether discarding would lose anything, saved or not. */
    changed: dirty || contentChanged(stored.fields, discardTo.current.fields),
    save: () => store(false),
    discard,
  }
}
