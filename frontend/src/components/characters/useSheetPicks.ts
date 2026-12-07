import { useState, useEffect, useCallback, useRef } from 'react'
import type { Dispatch, RefObject, SetStateAction } from 'react'
import { content as contentApi } from '../../api'
import { sheetContext, withoutPendingFrom } from './sheetPrompts'
import type { PromptRequest } from './sheetPrompts'
import { planPick, type PickChoice } from './onPick'
import { actionPrompts, planAction } from './sheetActions'
import type { ActionStep } from './sheetActions'
import type { SheetDocument } from './LayoutRenderer'
import type { Character, Values } from './useCharacterData'

// A picked entry's own properties, or a freeform entry's values.
export type Entry = Record<string, unknown> | null | undefined

// A typed field's `on_change` waits for a pause in the typing, so "12" runs
// it once, not once for "1" and again for "12".
const ON_CHANGE_DELAY_MS = 400
const TYPED_FIELDS = new Set(['text', 'number', 'textarea'])

interface Options {
  characterId: string
  character: Character | null
  document: SheetDocument | null
  dataRef: RefObject<Values>
  liveIdRef: RefObject<string>
  followUpTimersRef: RefObject<Map<string, ReturnType<typeof setTimeout>>>
  followUpRef: RefObject<(name: string) => void>
  applyPatch: (patch: Values) => void
  setChoices: Dispatch<SetStateAction<PickChoice[]>>
  setPrompts: Dispatch<SetStateAction<PromptRequest[]>>
  setError: Dispatch<SetStateAction<string>>
}

/**
 * A change made on the sheet, followed up: the field's `on_change` writes and
 * prompts, and for a content_ref the picked entry and its `on_pick` rules -
 * grants, choices to make and prompts to answer.
 */
export default function useSheetPicks({
  characterId,
  character,
  document,
  dataRef,
  liveIdRef,
  followUpTimersRef,
  followUpRef,
  applyPatch,
  setChoices,
  setPrompts,
  setError,
}: Options) {
  // Entries the player just picked, overlaid on the resolved ones until the
  // next save brings them back from the server. Without it a derived value -
  // "a wizard casts spells" - would lag the pick by a round trip.
  const [pickedEntries, setPickedEntries] = useState<Record<string, Entry>>({})
  // The same, as of the latest pick: a grant read straight after a pick - by
  // the pick's own rules, or by the prompt that made it - must see the entry
  // picked, which the state holds only from the next render.
  const pickedEntriesRef = useRef<Record<string, Entry>>({})

  // Resolve entry ids against the catalog, for a grant that should become a
  // reference only when the content is really installed.
  const lookup = useCallback(
    async (ids: string[]) =>
      (await contentApi.resolve(character?.schema_ref || '', ids))?.entries || {},
    [character?.schema_ref]
  )

  // The field's `on_change`: writes and prompts that follow a change, read
  // against the sheet with the new value - a box ticked that asks what for.
  // Its writes are saved as they are, without an `on_change` of their own, so
  // one change cannot set off another.
  const runFollowUp = useCallback(
    (name: string) => {
      const followUp = document?.fields?.[name]?.on_change
      if (!Array.isArray(followUp) || !followUp.length) return
      const entries = { ...(character?.entries || {}), ...pickedEntries }
      const action = { name, label: name, steps: followUp as ActionStep[] }
      const context = sheetContext(document, dataRef.current, entries)
      const patch = planAction(action, { document, data: dataRef.current, context, entries })
      if (Object.keys(patch).length) applyPatch(patch)
      const opened = actionPrompts(action)
      if (opened.length) setPrompts((prev) => [...prev, ...opened.map((prompt) => ({ prompt }))])
    },
    [applyPatch, document, character?.entries, pickedEntries, dataRef, setPrompts]
  )
  useEffect(() => {
    followUpRef.current = runFollowUp
  }, [runFollowUp, followUpRef])

  const onChange = useCallback(
    async (name: string, value: unknown, meta?: unknown) => {
      const definition = document?.fields?.[name]
      const followUp = definition?.on_change
      // `on_change` follows a change the player makes by hand. A write the
      // sheet makes - an action's, a prompt's pick - comes marked `written`
      // and is saved as it is.
      const written = Boolean(
        meta && typeof meta === 'object' && (meta as { written?: unknown }).written
      )
      if (written) {
        applyPatch({ [name]: value })
      } else if (
        Array.isArray(followUp) &&
        followUp.length &&
        TYPED_FIELDS.has(definition?.type ?? 'text')
      ) {
        // Typed: once the typing stops. Its timer is set before the save's,
        // so it runs first and its writes join that save.
        const timers = followUpTimersRef.current
        const waiting = timers.get(name)
        if (waiting) clearTimeout(waiting)
        timers.set(
          name,
          setTimeout(() => {
            timers.delete(name)
            followUpRef.current(name)
          }, ON_CHANGE_DELAY_MS)
        )
        applyPatch({ [name]: value })
      } else {
        applyPatch({ [name]: value })
        runFollowUp(name)
      }

      if (definition?.type !== 'content_ref') return

      // The picked entry's own properties: from the browser that picked it,
      // from the value itself for a freeform entry, or fetched as a last resort.
      const picked = value as { _inline?: boolean; _ref?: string } | null | undefined
      const pickedFor = characterId
      let entry: Entry =
        meta && typeof meta === 'object' && 'entry' in meta
          ? ((meta as { entry: Entry }).entry ?? null)
          : undefined
      if (entry === undefined) {
        if (!picked) entry = null
        else if (picked._inline) entry = picked as Record<string, unknown>
        else if (picked._ref) {
          const resolved: Record<string, { missing?: boolean; data?: Values; name?: string }> =
            await lookup([picked._ref]).catch(() => ({}))
          if (liveIdRef.current !== pickedFor) return
          const found = resolved[picked._ref]
          entry = found && !found.missing ? { ...(found.data || {}), name: found.name } : null
        }
      }
      const ref = picked?._ref
      if (entry && ref) {
        pickedEntriesRef.current = { ...pickedEntriesRef.current, [ref]: entry }
        setPickedEntries((prev) => ({ ...prev, [ref]: entry }))
      }

      const rules = definition.on_pick
      if (!Array.isArray(rules) || !rules.length) return
      try {
        const plan = await planPick({
          document: document ?? {},
          data: dataRef.current,
          field: name,
          entry: entry ?? null,
          lookup,
          // Read only when a granted entry's per-entry `default_from` needs it.
          sheet: () =>
            sheetContext(document, dataRef.current, {
              ...(character?.entries || {}),
              ...pickedEntriesRef.current,
            }),
        })
        if (liveIdRef.current !== pickedFor) return
        // A new pick replaces the old one's prompts, answered or put off.
        const dropped = withoutPendingFrom(dataRef.current, name)
        if (Object.keys(plan.patch).length || Object.keys(dropped).length) {
          applyPatch({ ...(plan.patch as Values), ...dropped })
        }
        if (plan.choices.length) setChoices((prev) => [...prev, ...plan.choices])
        if (plan.prompts.length) {
          const opened = plan.prompts.map((prompt) => ({
            prompt,
            source: name,
            ref: ref || undefined,
            row: entry ?? null,
          }))
          setPrompts((prev) => [...prev.filter((item) => item.source !== name), ...opened])
        }
      } catch (e) {
        // A pick that could not be followed up is still a pick: the value is
        // saved, and the player can add what it would have granted by hand.
        setError((e as Error).message)
      }
    },
    [
      applyPatch,
      characterId,
      document,
      lookup,
      runFollowUp,
      character?.entries,
      dataRef,
      liveIdRef,
      followUpTimersRef,
      followUpRef,
      setChoices,
      setPrompts,
      setError,
    ]
  )
  // The sheet's change handler. onChange never rejects - a follow-up that
  // fails lands in `error` - so the sheet need not wait on it.
  const onSheetChange = useCallback(
    (name: string, value: unknown, meta?: unknown) => void onChange(name, value, meta),
    [onChange]
  )

  return { pickedEntries, pickedEntriesRef, lookup, onChange, onSheetChange }
}
