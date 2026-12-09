import { useState, useEffect, useCallback, useMemo, useRef } from 'react'
import type { RefObject } from 'react'
import { content as contentApi } from '../../api'
import type { BrowseEntries, PromptOutcome } from './PromptDialog'
import {
  findPrompt,
  planPrompt,
  listPick,
  planGrants,
  sheetContext,
  startPrompt,
  visibleSteps,
  withPending,
  withoutPending,
} from './sheetPrompts'
import type { Answers, PromptRequest } from './sheetPrompts'
import { applyChoice, type PickChoice } from './onPick'
import { planAction } from './sheetActions'
import type { SheetDocument } from './LayoutRenderer'
import type { Character, Opening, Values } from './useCharacterData'
import type useSheetPicks from './useSheetPicks'
import type { Entry } from './useSheetPicks'

// A choice a pick asked for - "choose 2 skills" - as onPick plans it.
type Choice = PickChoice
// A prompt confirmed in the chain the one on screen belongs to, kept so Back
// can take it back: the request, how it was answered, and the sheet and the
// queue as they stood before it.
interface ConfirmedPrompt {
  request: PromptRequest
  answers: Answers
  skipped: string[]
  before: Values
  rest: PromptRequest[]
}

/**
 * What is waiting to be asked: the choices picks asked for, the prompts after
 * them, and the chain of prompts confirmed so far. Held apart from the flow
 * that works them, because loading a character and following up a pick both
 * add to or empty them.
 */
export function usePromptQueueState() {
  // Choices a pick asked for - "choose 2 skills" - shown one at a time.
  const [choices, setChoices] = useState<Choice[]>([])
  // The sheet's prompts waiting to be shown, after any choice: a level's hit
  // points and feat, a background's ability increases.
  const [prompts, setPrompts] = useState<PromptRequest[]>([])
  // The prompts confirmed since the queue was last empty, latest last.
  const [chain, setChain] = useState<ConfirmedPrompt[]>([])
  // Empties all three, for a move to another character.
  const clearQueues = useCallback(() => {
    setChoices([])
    setPrompts([])
    setChain([])
  }, [])
  return { choices, setChoices, prompts, setPrompts, chain, setChain, clearQueues }
}

interface Options {
  characterId: string
  character: Character | null
  document: SheetDocument | null
  loading: boolean
  readOnly: boolean
  owned: boolean
  dataRef: RefObject<Values>
  openingRef: RefObject<Opening>
  applyPatch: (patch: Values) => void
  restoreData: (before: Values) => void
  onChange: ReturnType<typeof useSheetPicks>['onChange']
  lookup: ReturnType<typeof useSheetPicks>['lookup']
  pickedEntries: Record<string, Entry>
  pickedEntriesRef: RefObject<Record<string, Entry>>
  queue: ReturnType<typeof usePromptQueueState>
}

/**
 * The sheet's prompts and choices, worked one at a time: the start prompt
 * opening by itself, a prompt confirmed into the sheet (its picks followed up
 * like ones by hand), put off, gone back from, or opened again.
 */
export default function usePromptQueue({
  characterId,
  character,
  document,
  loading,
  readOnly,
  owned,
  dataRef,
  openingRef,
  applyPatch,
  restoreData,
  onChange,
  lookup,
  pickedEntries,
  pickedEntriesRef,
  queue,
}: Options) {
  const { choices, setChoices, prompts, setPrompts, chain, setChain } = queue
  // The characters of the prompts still being confirmed - their picks and
  // grants waiting on the catalog. The next prompt waits for them, so it
  // reads, and Back takes back, the sheet as the one before left it.
  const [settlingFor, setSettlingFor] = useState<string[]>([])
  // The prompt the player last confirmed, put off or went back from: a second
  // click before the next one shows does nothing.
  const handledRef = useRef<PromptRequest | null>(null)

  // The prompts: opened by a pick, an action or a <g-action prompt> button,
  // shown one at a time once no choice is waiting.
  const openPrompt = useCallback(
    (request: PromptRequest) => setPrompts((prev) => [...prev, request]),
    [setPrompts]
  )
  const settling = settlingFor.filter((id) => id === characterId).length
  const currentPrompt = choices.length || settling ? undefined : prompts[0]
  const currentDefinition = currentPrompt ? findPrompt(document, currentPrompt.prompt) : undefined
  const entriesForSheet = useMemo(
    () => ({ ...(character?.entries || {}), ...pickedEntries }),
    [character?.entries, pickedEntries]
  )
  // Worked out when a prompt opens: its answers read the sheet as it stood.
  const promptSheet = useMemo(
    () => (currentPrompt ? sheetContext(document, dataRef.current, entriesForSheet) : {}),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [currentPrompt, document]
  )
  // A sheet's start prompt - a new character's first level - opens by itself,
  // once each time the character is opened, and only for its own player: a
  // GM let into the sheet through a campaign does not get it.
  const startedRef = useRef('')
  useEffect(() => {
    if (loading || readOnly || !owned || !document || !character) return
    if (startedRef.current === character.id) return
    startedRef.current = character.id
    const name = startPrompt(
      document,
      sheetContext(document, dataRef.current, character.entries || {})
    )
    if (name) openPrompt({ prompt: name })
  }, [loading, readOnly, owned, document, character, openPrompt, dataRef])

  // A prompt the sheet no longer has, or with no question for this character,
  // is passed over rather than shown empty.
  useEffect(() => {
    if (!currentPrompt) return
    if (
      !currentDefinition ||
      !visibleSteps(currentDefinition, promptSheet, {}, currentPrompt.row).length
    ) {
      setPrompts((prev) => prev.slice(1))
    }
  }, [currentPrompt, currentDefinition, promptSheet, setPrompts])

  // A chain ends once nothing is left to ask: a prompt opened after that is
  // the start of another, and Back from it has nothing to take back.
  useEffect(() => {
    if (!settling && !prompts.length && !choices.length && chain.length) setChain([])
  }, [settling, prompts.length, choices.length, chain.length, setChain])

  const browseEntries = useCallback<BrowseEntries>(
    (contentType, filters, page, pageSize) =>
      contentApi.browse(character?.schema_ref || '', contentType, {
        filters,
        page,
        page_size: pageSize,
      }),
    [character?.schema_ref]
  )

  // Taken once per prompt shown: answered, put off or gone back from.
  const takePrompt = (): PromptRequest | undefined => {
    const request = prompts[0]
    if (!request || handledRef.current === request) return undefined
    handledRef.current = request
    return request
  }

  const confirmPrompt = (answers: Answers, outcome?: PromptOutcome) => {
    if (!takePrompt()) return
    const confirmedFor = characterId
    setSettlingFor((prev) => [...prev, confirmedFor])
    void confirmPromptNow(answers, outcome).finally(() =>
      setSettlingFor((prev) => {
        const index = prev.indexOf(confirmedFor)
        return index < 0 ? prev : prev.filter((_, i) => i !== index)
      })
    )
  }

  const confirmPromptNow = async (answers: Answers, outcome?: PromptOutcome) => {
    const request = prompts[0]
    const definition = findPrompt(document, request?.prompt)
    setPrompts((prev) => prev.slice(1))
    if (!request || !definition) return
    // Kept so Back from the prompt after it can take it back.
    const asked: PromptRequest = {
      prompt: request.prompt,
      source: request.source,
      ref: request.ref,
      row: request.row,
    }
    // Built here, not in the updater, which React runs later - once this
    // prompt's writes are already in `dataRef`.
    const confirmed: ConfirmedPrompt = {
      request: asked,
      answers,
      skipped: outcome?.skipped || [],
      before: dataRef.current,
      rest: prompts.slice(1),
    }
    setChain((prev) => [...prev, confirmed])
    const plan = planPrompt(definition, {
      document,
      data: dataRef.current,
      context: promptSheet,
      answers,
      row: request.row,
      source: request.source,
    })
    // The plain writes land at once, before anything waits on the catalog, so
    // a change the player makes meanwhile is not overwritten by them. A page
    // skipped leaves its `later` prompt among the choices to make, opened
    // from the same pick, so what it adds is recorded where this prompt's is.
    const patch: Values = { ...plan.patch, ...withoutPending(dataRef.current, request) }
    for (const later of outcome?.later || []) {
      if (!findPrompt(document, later)) continue
      Object.assign(
        patch,
        withPending(
          { ...dataRef.current, ...patch },
          { prompt: later, source: request.source, ref: request.ref }
        )
      )
    }
    applyPatch(patch)
    // Each content_ref pick goes the way a pick by hand goes, so its own
    // on_pick runs - a feat's prompt joining the queue after this one. A
    // content_list's row added or taken out is made against the list as the
    // picks before it left it, grants they made into it included.
    const confirmedFor = openingRef.current
    for (const pick of plan.picks) {
      if ('value' in pick) {
        await onChange(pick.field, pick.value, { entry: pick.entry, written: true })
        if (openingRef.current !== confirmedFor) return
      } else {
        const change = listPick(dataRef.current, pick)
        if (Object.keys(change).length) applyPatch(change)
      }
    }
    // The grants last, into the lists as the picks left them: a pick then
    // neither writes over a grant into its list nor takes back a grant
    // recorded under the field it picks. Grants ask the catalog which ids it
    // has, as a pick's grants do, and read the sheet once it answers.
    if (plan.grants.length) {
      const granted = await planGrants(plan.grants, {
        document,
        data: () => dataRef.current,
        lookup,
        sheet: () =>
          sheetContext(document, dataRef.current, {
            ...(character?.entries || {}),
            ...pickedEntriesRef.current,
          }),
      })
      if (openingRef.current !== confirmedFor) return
      if (Object.keys(granted).length) applyPatch(granted)
    }
    if (plan.prompts.length) {
      setPrompts((prev) => [...prev, ...plan.prompts.map((prompt) => ({ prompt }))])
    }
  }

  // Put off: kept under «Choices to make» only when a pick opened it. A prompt
  // a button opened is opened again by pressing the button, so it is let go.
  const skipPrompt = () => {
    const request = takePrompt()
    if (!request) return
    setPrompts((prev) => prev.slice(1))
    // Put off, it breaks the chain: Back from the next prompt does not reach
    // past it.
    setChain([])
    // A prompt with `on_skip` is not kept for later: putting it aside makes
    // those writes instead - the box that opened it, unticked.
    const onSkip = findPrompt(document, request?.prompt)?.on_skip
    if (request && !readOnly && Array.isArray(onSkip) && onSkip.length) {
      const action = { name: request.prompt, label: request.prompt, steps: onSkip }
      const context = sheetContext(document, dataRef.current, entriesForSheet)
      const patch = planAction(action, {
        document,
        data: dataRef.current,
        context,
        entries: entriesForSheet,
      })
      if (Object.keys(patch).length) applyPatch(patch)
      return
    }
    if (request?.source && !readOnly) {
      const patch = withPending(dataRef.current, request)
      if (Object.keys(patch).length) applyPatch(patch)
    }
  }

  // Back from a paged prompt's first page: the prompt confirmed before it is
  // taken back - the sheet and the queue as they were - and opened again on
  // its last page, with its answers. It has finished being confirmed: the
  // prompt after it shows only then.
  const backPrompt = () => {
    const entry = chain[chain.length - 1]
    if (!entry || !takePrompt()) return
    restoreData(entry.before)
    setChoices([])
    setChain((prev) => prev.slice(0, -1))
    setPrompts([
      { ...entry.request, answers: entry.answers, skipped: entry.skipped, atEnd: true },
      ...entry.rest,
    ])
  }

  // A prompt put off, opened again: with the entry its pick read, fetched anew.
  const reopenPrompt = async (request: PromptRequest) => {
    let row: Values | null = null
    if (request.ref) {
      const openedFor = openingRef.current
      const resolved: Record<string, { missing?: boolean; data?: Values; name?: string }> =
        await lookup([request.ref]).catch(() => ({}))
      // Not into another sheet's queue, if the player has moved on.
      if (openingRef.current !== openedFor) return
      const found = resolved[request.ref]
      if (found && !found.missing) row = { ...(found.data || {}), name: found.name }
    }
    openPrompt({ ...request, row })
  }

  const confirmChoice = (picked: string[]) => {
    const [choice, ...rest] = choices
    applyPatch(applyChoice({ data: dataRef.current, choice, picked }))
    setChoices(rest)
  }

  return {
    openPrompt,
    currentPrompt,
    currentDefinition,
    promptSheet,
    browseEntries,
    confirmPrompt,
    skipPrompt,
    backPrompt,
    reopenPrompt,
    confirmChoice,
  }
}
