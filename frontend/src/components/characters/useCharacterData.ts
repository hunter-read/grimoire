import { useState, useEffect, useLayoutEffect, useCallback, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { characters as charactersApi } from '../../api'
import type { Schema } from '../../api'
import { useAuth } from '../../context/AuthContext'
import { characterDraftKey, clearDraft } from '../../utils/noteDrafts'
import { OVERRIDES_KEY } from './expressions'
import { findSheetDraft, keepSheetDraft, sheetSaveBody } from './sheetDraft'
import type { SheetDraft } from './sheetDraft'
import type { PortraitPatch } from './characterMedia'
import type { SheetDocument } from './LayoutRenderer'

export type Character = Schema<'CharacterDetail'>
export type Values = Record<string, unknown>

// Edits are saved on a short debounce rather than on a Save button: a sheet is
// filled in field by field over a session, and losing a column of scores to a
// forgotten click is the kind of thing that stops people trusting the feature.
const SAVE_DELAY_MS = 600

// Whether sending the same edits again could work: the connection dropped or
// the server failed, rather than refusing them. A refusal would only fail again
// and hold up every edit after it.
function retryable(error: unknown): boolean {
  const status = (error as { status?: unknown } | null)?.status
  return typeof status !== 'number' || status >= 500 || status === 408 || status === 429
}

/**
 * One character and its sheet's values: loaded for the route's character,
 * edited locally and saved on a debounce, one save after another.
 *
 * `clearQueues` empties the prompt and choice queues when the route moves to
 * another character, so nothing of the one before carries over.
 */
export default function useCharacterData(characterId: string, clearQueues: () => void) {
  const { t } = useTranslation()
  const userId = useAuth()?.user?.id
  // Read when the sheet closes, after the render that knew it.
  const userIdRef = useRef(userId)
  useEffect(() => {
    userIdRef.current = userId
  }, [userId])

  const [loading, setLoading] = useState(true)
  const [character, setCharacter] = useState<Character | null>(null)
  const [document, setDocument] = useState<SheetDocument | null>(null)
  const [data, setData] = useState<Values>({})
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [savedAt, setSavedAt] = useState<number | null>(null)
  // Edits that failed to save the last time this sheet closed, to offer back.
  const [draft, setDraft] = useState<SheetDraft | null>(null)
  // The character's `updated_at` as last loaded or saved, kept with a draft.
  const updatedAtRef = useRef<string | null>(null)
  useEffect(() => {
    updatedAtRef.current = character?.updated_at ?? null
  }, [character])

  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  // A typed field's `on_change` waiting for the typing to stop, one per field,
  // and the function that runs it - the latest, so it reads the sheet as it is
  // when it fires.
  const followUpTimersRef = useRef(new Map<string, ReturnType<typeof setTimeout>>())
  const followUpRef = useRef<(name: string) => void>(() => {})
  // Saves run one after another. Two in flight at once can land in either
  // order, and the earlier reply would put back what the later edit changed -
  // a moved row moving back, a letter typed vanishing.
  const queueRef = useRef<Promise<unknown>>(Promise.resolve())
  const pendingRef = useRef<Values>({})
  // Fields to hand back to their automatic value on the next save.
  const unsetRef = useRef(new Set<string>())
  // The latest data, for the pick planner: it runs after an await, when the
  // `data` a callback closed over may already be stale.
  const dataRef = useRef<Values>({})
  useEffect(() => {
    dataRef.current = data
  }, [data])
  // The character on screen. Work that waited - on the catalog, on a pick's
  // follow-up - checks it before writing, and drops what it worked out for a
  // character the player has since left: the route keeps this view mounted,
  // so `dataRef` and the save queue would otherwise take it into the next one.
  const liveIdRef = useRef(characterId)
  useLayoutEffect(() => {
    liveIdRef.current = characterId
  }, [characterId])
  // The character the sheet and queues were last loaded for.
  const loadedIdRef = useRef(characterId)
  // The character whose sheet is open, or null once it has closed: a save that
  // fails after that has no queue left to go back to.
  const openIdRef = useRef<string | null>(characterId)
  useEffect(() => {
    openIdRef.current = characterId
    return () => {
      openIdRef.current = null
    }
  }, [characterId])

  useEffect(() => {
    let cancelled = false
    // Catches its own failure into `error`.
    void (async () => {
      setLoading(true)
      // Nothing of the character before carries over: not its sheet, which
      // another character's start prompt would be read from, nor its queue.
      // Only on a move to another character - the language changing reloads
      // this one, and its prompts and choices exist nowhere else.
      if (loadedIdRef.current !== characterId) {
        loadedIdRef.current = characterId
        setDocument(null)
        setDraft(null)
        clearQueues()
      }
      try {
        const loaded = await charactersApi.get(characterId)
        if (cancelled) return
        setCharacter(loaded)
        setData(loaded.data || {})
        setDraft(findSheetDraft(characterDraftKey(userId, characterId), loaded.data || {}))

        if (!loaded.schema_missing) {
          const schema = await charactersApi.getSchema(loaded.schema_ref)
          if (!cancelled) setDocument(schema.document as SheetDocument)
        }
        setError('')
      } catch (e) {
        if (!cancelled) setError((e as Error).message || t('characters.loadFailed'))
      } finally {
        if (!cancelled) setLoading(false)
      }
    })()
    return () => {
      cancelled = true
    }
  }, [characterId, t, clearQueues, userId])

  // Every edit waiting to be saved, taken off the queue for one request.
  const takePending = useCallback(() => {
    const pending = { data: pendingRef.current, unset: [...unsetRef.current] }
    pendingRef.current = {}
    unsetRef.current = new Set()
    return pending
  }, [])

  // Flush any pending edit on unmount, so navigating away mid-debounce does not
  // drop the last thing typed. If that save fails, the view is gone and cannot
  // say so: the edits are kept in this browser and offered back on the next
  // open instead.
  useEffect(
    () => () => {
      // A typed field's `on_change` still waiting runs now, so its writes go
      // out with the edit that set it off.
      const waiting = [...followUpTimersRef.current]
      followUpTimersRef.current.clear()
      for (const [name, timer] of waiting) {
        clearTimeout(timer)
        followUpRef.current(name)
      }
      if (timerRef.current) clearTimeout(timerRef.current)
      const { data, unset } = takePending()
      if (Object.keys(data).length || unset.length) {
        const key = characterDraftKey(userIdRef.current, characterId)
        const updatedAt = updatedAtRef.current
        queueRef.current = queueRef.current
          .then(() => charactersApi.update(characterId, sheetSaveBody(data, unset)))
          .catch(() => keepSheetDraft(key, data, unset, updatedAt))
      }
    },
    [characterId, takePending]
  )

  // Put a failed save's edits back for the next one to send. Anything edited
  // since is newer and stays as it is.
  const putBack = useCallback((data: Values, unset: string[]) => {
    const pending = pendingRef.current
    const resets = unsetRef.current
    const back: Values = {}
    for (const [name, value] of Object.entries(data)) {
      if (!(name in pending) && !resets.has(name)) back[name] = value
    }
    pendingRef.current = { ...back, ...pending }
    for (const name of unset) if (!(name in pending)) resets.add(name)
  }, [])

  // Queue a request behind any save still in flight.
  const enqueue = useCallback(<T>(request: () => Promise<T>): Promise<T> => {
    const next = queueRef.current.then(request)
    queueRef.current = next.catch(() => {})
    return next
  }, [])

  const save = useCallback(async () => {
    // Taken when this save's turn comes, not when it was queued, so one save
    // carries every edit made while the one before it was in flight.
    const { data: payload, unset } = takePending()
    if (!Object.keys(payload).length && !unset.length) return
    const updatedAt = updatedAtRef.current
    setSaving(true)
    try {
      const updated = await charactersApi.update(characterId, sheetSaveBody(payload, unset))
      // The server is the authority on both coercion and computed values, so
      // take its version of the data back rather than keeping the local guess -
      // except for edits made since this save went out, which it has not seen
      // yet and the next save will send.
      const next: Values = { ...(updated.data || {}), ...pendingRef.current }
      for (const name of unsetRef.current) delete next[name]
      dataRef.current = next
      setCharacter(updated)
      setData(next)
      setSavedAt(Date.now())
      setError('')
    } catch (e) {
      if (openIdRef.current !== characterId) {
        // The sheet closed while this save was out: keep the edits the way the
        // closing flush does, to offer back on the next open.
        keepSheetDraft(characterDraftKey(userIdRef.current, characterId), payload, unset, updatedAt)
      } else if (retryable(e)) {
        // Still on screen, so they go out with the next save, or are kept as a
        // draft if the sheet closes before one gets through.
        putBack(payload, unset)
      }
      setError((e as Error).message)
    } finally {
      setSaving(false)
    }
  }, [characterId, takePending, putBack])

  const flush = useCallback(() => enqueue(save), [enqueue, save])

  const schedule = useCallback(() => {
    if (timerRef.current) clearTimeout(timerRef.current)
    // save() catches its own failure into `error`, so the flush never rejects.
    timerRef.current = setTimeout(() => void flush(), SAVE_DELAY_MS)
  }, [flush])

  const applyPatch = useCallback(
    (patch: Values) => {
      dataRef.current = { ...dataRef.current, ...patch }
      setData((prev) => ({ ...prev, ...patch }))
      pendingRef.current = { ...pendingRef.current, ...patch }
      // Setting a field again cancels a reset still waiting to be saved.
      for (const name of Object.keys(patch)) unsetRef.current.delete(name)
      schedule()
    },
    [schedule]
  )

  // Hand a field back to its `default_from` value.
  const onReset = useCallback(
    (name: string) => {
      const next = { ...dataRef.current }
      delete next[name]
      dataRef.current = next
      setData(next)
      const pending = { ...pendingRef.current }
      delete pending[name]
      pendingRef.current = pending
      unsetRef.current.add(name)
      schedule()
    },
    [schedule]
  )

  // Put the sheet back as it was: what changed since set back, what was added
  // since handed back to nothing. Saved like any edit.
  const restoreData = useCallback(
    (before: Values) => {
      const now = dataRef.current
      const patch: Values = {}
      const gone: string[] = []
      for (const name of new Set([...Object.keys(now), ...Object.keys(before)])) {
        if (!(name in before)) gone.push(name)
        else if (JSON.stringify(before[name]) !== JSON.stringify(now[name])) {
          patch[name] = before[name]
        }
      }
      if (Object.keys(patch).length) applyPatch(patch)
      if (!gone.length) return
      const next = { ...dataRef.current }
      const pending = { ...pendingRef.current }
      for (const name of gone) {
        delete next[name]
        delete pending[name]
        unsetRef.current.add(name)
      }
      dataRef.current = next
      pendingRef.current = pending
      setData(next)
      schedule()
    },
    [applyPatch, schedule]
  )

  // Overrule a computed value, or with `undefined` return it to its formula.
  // Saved whole, the way the server expects it: leaving a name out is the reset.
  const onOverride = useCallback(
    (name: string, value: unknown) => {
      const overrides: Values = { ...((dataRef.current?.[OVERRIDES_KEY] as Values) || {}) }
      if (value === undefined || value === null || value === '') delete overrides[name]
      else overrides[name] = value
      applyPatch({ [OVERRIDES_KEY]: overrides })
    },
    [applyPatch]
  )

  // An image field's picture changed on the server. Taken into the local data
  // only: the value names a file the upload already stored, so there is
  // nothing to save, and saving it would be refused anyway.
  const onImageChanged = useCallback((field: string, value: string | null) => {
    const next = { ...dataRef.current }
    if (value) next[field] = value
    else delete next[field]
    dataRef.current = next
    setData(next)
  }, [])

  // Put a kept draft's edits back on the sheet, saved like any edit, or let it go.
  const restoreDraft = useCallback(() => {
    if (!draft) return
    if (Object.keys(draft.data).length) applyPatch(draft.data)
    for (const name of draft.unset) onReset(name)
    clearDraft(characterDraftKey(userId, characterId))
    setDraft(null)
  }, [draft, applyPatch, onReset, userId, characterId])

  const discardDraft = useCallback(() => {
    clearDraft(characterDraftKey(userId, characterId))
    setDraft(null)
  }, [userId, characterId])

  const onPortraitChanged = useCallback(
    (patch: PortraitPatch) => setCharacter((prev) => (prev ? { ...prev, ...patch } : prev)),
    []
  )

  const exportCharacter = async () => {
    try {
      const payload = await charactersApi.export(characterId)
      const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      // `window.document`, not `document`: this hook has a `document` state
      // holding the schema, which shadows the global one.
      const link = window.document.createElement('a')
      link.href = url
      link.download = `${(character?.name || 'character').replace(/[^\w-]+/g, '-')}.json`
      link.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const rename = async (name: string) => {
    try {
      const updated = await enqueue(() => charactersApi.update(characterId, { name }))
      setCharacter(updated)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  return {
    loading,
    character,
    setCharacter,
    document,
    data,
    error,
    setError,
    saving,
    savedAt,
    dataRef,
    liveIdRef,
    followUpTimersRef,
    followUpRef,
    applyPatch,
    onReset,
    restoreData,
    onOverride,
    onImageChanged,
    onPortraitChanged,
    exportCharacter,
    rename,
    draft,
    restoreDraft,
    discardDraft,
  }
}
