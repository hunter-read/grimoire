import { useState, useMemo } from 'react'
import { useParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { LuTriangleAlert } from 'react-icons/lu'
import PageLoader from '../components/PageLoader'
import CharacterSheet from '../components/characters/CharacterSheet'
import ChoiceDialog from '../components/characters/ChoiceDialog'
import PromptDialog from '../components/characters/PromptDialog'
import { PromptLauncher, withoutPending } from '../components/characters/sheetPrompts'
import AllValuesDialog from '../components/characters/AllValuesDialog'
import SheetPrintView from '../components/characters/print/SheetPrintView'
import RawCharacterData from '../components/characters/RawCharacterData'
import PortraitDialog from '../components/characters/PortraitDialog'
import { CharacterMediaContext } from '../components/characters/characterMedia'
import type { CharacterMedia } from '../components/characters/characterMedia'
import { card } from '../components/characters/characterStyles'
import CharacterDetailHeader from '../components/characters/CharacterDetailHeader'
import PendingPromptsNotice from '../components/characters/PendingPromptsNotice'
import UnsavedDraftNotice from '../components/characters/UnsavedDraftNotice'
import useCharacterData from '../components/characters/useCharacterData'
import useKeepAwake from '../hooks/useKeepAwake'
import useSheetPicks from '../components/characters/useSheetPicks'
import usePromptQueue, { usePromptQueueState } from '../components/characters/usePromptQueue'

/**
 * One character's sheet, rendered from its schema.
 *
 * The schema is fetched separately from the character because it is the same
 * for every character built on it, and because a character whose schema is no
 * longer installed must still open — it renders read-only from stored data
 * rather than 404ing.
 *
 * Loading and saving live in `useCharacterData`, a change's follow-ups in
 * `useSheetPicks`, and the prompts and choices in `usePromptQueue`.
 */
export default function CharacterDetailView() {
  // A sheet in play stays on screen between turns (issue #1092).
  useKeepAwake()
  const { characterId = '' } = useParams()
  const { t } = useTranslation()

  const queue = usePromptQueueState()
  const { choices, setChoices, setPrompts, prompts, chain } = queue
  const {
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
    openingRef,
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
  } = useCharacterData(characterId, queue.clearQueues)

  // Every value, whatever the sheet's layout chooses to show.
  const [showingAll, setShowingAll] = useState(false)
  // The sheet as it goes on paper.
  const [printing, setPrinting] = useState(false)
  // The art, large: where it is seen properly, and where the owner frames it.
  const [showingPortrait, setShowingPortrait] = useState(false)

  const { pickedEntries, pickedEntriesRef, lookup, onChange, onSheetChange } = useSheetPicks({
    character,
    document,
    dataRef,
    openingRef,
    followUpTimersRef,
    followUpRef,
    applyPatch,
    setChoices,
    setPrompts,
    setError,
  })

  // `owned` is false only for a sheet shared through a campaign; such a sheet
  // is still `editable` by the campaign's GM when its player lets them in.
  const owned = character?.owned !== false
  const readOnly = !(character?.editable ?? owned)
  const {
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
  } = usePromptQueue({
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
  })

  const media = useMemo<CharacterMedia | null>(
    () =>
      character
        ? {
            character,
            readOnly,
            onPortraitChanged,
            onImageChanged,
            onError: setError,
            openPortrait: () => setShowingPortrait(true),
          }
        : null,
    [character, readOnly, onPortraitChanged, onImageChanged, setError]
  )

  if (loading) return <PageLoader variant="d20" />

  if (!character) {
    return (
      <div style={{ padding: 24 }}>
        <p role="alert">{error || t('characters.notFound')}</p>
      </div>
    )
  }

  const sheetName = document?.name || character.schema_name || character.schema_ref

  return (
    <CharacterMediaContext.Provider value={media}>
      <div className="fade-in" style={{ padding: 24, maxWidth: 1400, margin: '0 auto' }}>
        <CharacterDetailHeader
          character={character}
          setCharacter={setCharacter}
          readOnly={readOnly}
          owned={owned}
          sheetName={sheetName}
          saving={saving}
          savedAt={savedAt}
          hasDocument={Boolean(document)}
          onShowAll={() => setShowingAll(true)}
          onOpenPortrait={() => setShowingPortrait(true)}
          onPortraitChanged={onPortraitChanged}
          onError={setError}
          onRename={rename}
          onExport={exportCharacter}
          onPrint={() => setPrinting(true)}
        />

        {error ? (
          <div role="alert" style={{ color: 'var(--danger)', marginBottom: 16 }}>
            {error}
          </div>
        ) : null}

        {character.schema_missing ? (
          <div
            style={{
              ...card,
              display: 'flex',
              gap: 8,
              alignItems: 'flex-start',
              padding: 12,
              marginBottom: 20,
              borderColor: 'var(--warning)',
              color: 'var(--text-dim)',
              fontSize: 13,
            }}
          >
            <LuTriangleAlert size={16} style={{ flexShrink: 0, marginTop: 1 }} />
            <div>{t('characters.schemaMissingHelp', { schema: character.schema_ref })}</div>
          </div>
        ) : null}

        <UnsavedDraftNotice
          draft={draft}
          document={document}
          data={data}
          updatedAt={character.updated_at ?? null}
          readOnly={readOnly}
          onRestore={restoreDraft}
          onDiscard={discardDraft}
        />

        <PendingPromptsNotice
          document={document}
          data={data}
          readOnly={readOnly}
          onReopen={reopenPrompt}
          onDismiss={(request) => applyPatch(withoutPending(dataRef.current, request))}
        />

        {document ? (
          <PromptLauncher.Provider value={readOnly ? null : openPrompt}>
            <CharacterSheet
              document={document}
              data={data}
              // A party member may read another player's sheet but not edit it; the
              // server refuses the write, so the controls should not be offered.
              readOnly={readOnly}
              onChange={onSheetChange}
              onReset={onReset}
              onOverride={onOverride}
              entries={{ ...(character.entries || {}), ...pickedEntries }}
              schemaId={character.schema_ref}
            />
          </PromptLauncher.Provider>
        ) : (
          <RawCharacterData data={data} />
        )}

        {showingAll ? (
          <AllValuesDialog
            document={document}
            data={data}
            entries={{ ...(character.entries || {}), ...pickedEntries }}
            schemaId={character.schema_ref}
            onChange={onSheetChange}
            onReset={onReset}
            onOverride={onOverride}
            readOnly={readOnly}
            onClose={() => setShowingAll(false)}
          />
        ) : null}

        {printing && document ? (
          <SheetPrintView
            name={character.name || t('characters.untitled')}
            sheetName={sheetName}
            document={document}
            data={data}
            entries={{ ...(character.entries || {}), ...pickedEntries }}
            schemaId={character.schema_ref}
            onClose={() => setPrinting(false)}
          />
        ) : null}

        {choices.length ? (
          <ChoiceDialog
            // Keyed so a second choice starts with nothing ticked.
            key={`${choices[0].source}:${choices[0].target}:${choices.length}`}
            choice={choices[0]}
            have={
              Array.isArray(data?.[choices[0].target]) ? (data[choices[0].target] as unknown[]) : []
            }
            sourceLabel={document?.fields?.[choices[0].source]?.label || choices[0].source}
            onConfirm={confirmChoice}
            onSkip={() => setChoices((prev) => prev.slice(1))}
          />
        ) : null}

        {currentPrompt && currentDefinition ? (
          <PromptDialog
            // Keyed so the next prompt starts with no answers, and one taken
            // back starts again with its own.
            key={`${currentPrompt.prompt}:${currentPrompt.source || ''}:${prompts.length}:${chain.length}`}
            prompt={currentDefinition}
            document={document}
            data={dataRef.current}
            context={promptSheet}
            row={currentPrompt.row}
            sourceLabel={
              currentPrompt.source
                ? document?.fields?.[currentPrompt.source]?.label || currentPrompt.source
                : undefined
            }
            browse={browseEntries}
            initialAnswers={currentPrompt.answers}
            initialSkipped={currentPrompt.skipped}
            startAtEnd={currentPrompt.atEnd}
            onConfirm={confirmPrompt}
            onSkip={skipPrompt}
            onBack={chain.length && !readOnly ? backPrompt : undefined}
          />
        ) : null}

        {showingPortrait ? (
          <PortraitDialog
            character={character}
            readOnly={readOnly}
            onChanged={onPortraitChanged}
            onError={setError}
            onClose={() => setShowingPortrait(false)}
          />
        ) : null}
      </div>
    </CharacterMediaContext.Provider>
  )
}
