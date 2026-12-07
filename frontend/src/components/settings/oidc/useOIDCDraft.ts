import { useState, useEffect, useCallback, useRef } from 'react'
import { settings as settingsApi } from '../../../api'
import { useUnsavedChanges } from '../settingsDirty'
import { BOOL_FIELDS, STRING_FIELDS, field, type Draft, type Settings } from './oidcSettings'

/**
 * The single sign-on settings as the server last sent them, and the form's
 * draft of them: loading (and retrying a failed load), mirroring each server
 * response into the draft without wiping an edit in progress, and reporting
 * typed-but-unsaved edits to the settings page.
 */
export function useOIDCDraft() {
  const [data, setData] = useState<Settings | null>(null)
  // The failed load itself, worded at render time.
  const [loadError, setLoadError] = useState<unknown>(null)
  const [draft, setDraft] = useState<Draft>({})
  const [secretDraft, setSecretDraft] = useState('') // empty = no change

  const reload = useCallback(() => {
    setLoadError(null)
    settingsApi.get().then(setData).catch(setLoadError)
  }, [])

  useEffect(() => {
    reload()
  }, [reload])

  // The server values the draft last mirrored, and the keys the next server
  // response should win for: a key maps to the value that was sent (it wins
  // only while the draft still holds that value) or to null (it always wins).
  const syncedRef = useRef<Draft>({})
  const adoptRef = useRef<Record<string, string | boolean | null>>({})
  const acceptServer = (updated: Settings, adopt: Record<string, string | boolean | null>) => {
    adoptRef.current = { ...adoptRef.current, ...adopt }
    setData(updated)
  }

  // Mirror server values into the draft as they arrive. A field edited since
  // the last mirror keeps the edit, so typing in one field while another saves
  // on blur isn't wiped by that save's response.
  useEffect(() => {
    if (!data) return
    const server: Draft = {}
    for (const k of STRING_FIELDS) server[k] = (field(data, k) as string | undefined) ?? ''
    for (const k of BOOL_FIELDS) server[k] = !!field(data, k)
    // Read the refs now: the updater below runs later, during the next render.
    const synced = syncedRef.current
    const adopt = adoptRef.current
    syncedRef.current = server
    adoptRef.current = {}
    setDraft((d) => {
      const next = { ...server }
      for (const k of Object.keys(server)) {
        if (!(k in d) || d[k] === synced[k]) continue
        if (k in adopt && (adopt[k] === null || adopt[k] === d[k])) continue
        next[k] = d[k]
      }
      return next
    })
  }, [data])

  // A text field saves when it loses focus, and the secret on its own Save:
  // anything typed but not yet saved is an unsaved edit.
  const dirty =
    !!data &&
    Object.keys(draft).length > 0 &&
    (secretDraft !== '' ||
      STRING_FIELDS.some(
        (k) =>
          !field(data, `${k}_env_locked`) &&
          (draft[k] ?? '') !== ((field(data, k) as string | undefined) ?? '')
      ))
  useUnsavedChanges('oidc', dirty)

  return {
    data,
    setData,
    loadError,
    reload,
    draft,
    setDraft,
    secretDraft,
    setSecretDraft,
    acceptServer,
  }
}
