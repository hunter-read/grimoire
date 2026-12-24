import type { Dispatch, SetStateAction } from 'react'
import { useNavigate } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import {
  LuArrowLeft,
  LuCheck,
  LuDownload,
  LuListTree,
  LuEye,
  LuPencil,
  LuPrinter,
} from 'react-icons/lu'
import SendButton from '../connectors/SendButton'
import CharacterPortrait from './CharacterPortrait'
import type { PortraitPatch } from './characterMedia'
import CharacterPlacement from './CharacterPlacement'
import GmEditAccess from './GmEditAccess'
import GiveToPlayer from './GiveToPlayer'
import { iconBtn, ghostBtn } from './characterStyles'
import type { Character } from './useCharacterData'

interface Props {
  character: Character
  setCharacter: Dispatch<SetStateAction<Character | null>>
  readOnly: boolean
  owned: boolean
  sheetName: string
  saving: boolean
  savedAt: number | null
  // Whether the sheet's schema is loaded, so its every value can be shown.
  hasDocument: boolean
  onShowAll: () => void
  onOpenPortrait: () => void
  onPortraitChanged: (patch: PortraitPatch) => void
  onError: (message: string) => void
  onRename: (name: string) => Promise<void>
  onExport: () => Promise<void>
  onPrint: () => void
}

/**
 * The character detail view's header: back to the list, the portrait, the
 * name, where the character is played and who may edit it, the save status,
 * and the all-values, print and export buttons.
 */
export default function CharacterDetailHeader({
  character,
  setCharacter,
  readOnly,
  owned,
  sheetName,
  saving,
  savedAt,
  hasDocument,
  onShowAll,
  onOpenPortrait,
  onPortraitChanged,
  onError,
  onRename,
  onExport,
  onPrint,
}: Props) {
  const navigate = useNavigate()
  const { t } = useTranslation()

  // Placement and edit access change only these; the sheet's values stay as
  // they are on screen, where an edit may still be waiting to save.
  const onPlacementChanged = (updated: Character) =>
    setCharacter((prev) =>
      prev
        ? {
            ...prev,
            campaign_id: updated.campaign_id,
            campaign_name: updated.campaign_name,
            campaign_has_gm: updated.campaign_has_gm,
            status: updated.status,
            gm_can_edit: updated.gm_can_edit,
          }
        : prev
    )

  // Handing the character on changes whose it is, not what it holds.
  const onTransferred = (updated: Character) =>
    setCharacter((prev) =>
      prev
        ? {
            ...prev,
            user_id: updated.user_id,
            owner_name: updated.owner_name,
            owned: updated.owned,
            editable: updated.editable,
            gm_can_edit: updated.gm_can_edit,
            transfer_candidates: updated.transfer_candidates,
          }
        : prev
    )

  const actionBtn = { ...ghostBtn, padding: 8 }

  return (
    <header
      style={{
        display: 'flex',
        alignItems: 'center',
        gap: 14,
        marginBottom: 20,
        flexWrap: 'wrap',
      }}
    >
      <button
        type="button"
        onClick={() => void navigate('/characters')}
        aria-label={t('characters.backToList')}
        title={t('characters.backToList')}
        style={iconBtn}
      >
        <LuArrowLeft size={18} />
      </button>
      <CharacterPortrait
        character={character}
        readOnly={readOnly}
        onChanged={onPortraitChanged}
        onError={onError}
        onOpen={onOpenPortrait}
      />
      <div style={{ flex: '1 1 240px', minWidth: 0 }}>
        {readOnly ? (
          <h1 style={{ margin: 0, fontSize: 22, fontWeight: 600 }}>
            {character.name || t('characters.untitled')}
          </h1>
        ) : (
          <input
            value={character.name || ''}
            placeholder={t('characters.untitled')}
            onChange={(e) =>
              setCharacter((prev) => (prev ? { ...prev, name: e.target.value } : prev))
            }
            onBlur={(e) => void onRename(e.target.value)}
            aria-label={t('characters.name')}
            style={{
              width: '100%',
              fontSize: 22,
              fontWeight: 600,
              background: 'none',
              border: 'none',
              borderBottom: '1px solid transparent',
              borderRadius: 0,
              color: 'var(--text)',
              padding: '2px 0',
            }}
          />
        )}
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            flexWrap: 'wrap',
            fontSize: 13,
            color: 'var(--text-muted)',
            marginTop: 2,
          }}
        >
          <span>{sheetName}</span>
          <CharacterPlacement
            character={character}
            // Where the character is played stays the player's, even when
            // they have let the GM edit the sheet itself.
            readOnly={!owned}
            onChanged={onPlacementChanged}
            onError={onError}
          />
          <GmEditAccess character={character} onChanged={onPlacementChanged} onError={onError} />
          <GiveToPlayer character={character} onTransferred={onTransferred} onError={onError} />
          {readOnly ? (
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
              · <LuEye size={13} aria-hidden="true" /> {t('characters.readOnlyParty')}
            </span>
          ) : !owned ? (
            <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
              · <LuPencil size={13} aria-hidden="true" /> {t('characters.gmEditing')}
            </span>
          ) : null}
        </div>
      </div>
      <span
        role="status"
        aria-live="polite"
        style={{ fontSize: 13, color: 'var(--text-muted)', minWidth: 64, textAlign: 'right' }}
      >
        {saving ? (
          t('characters.saving')
        ) : savedAt ? (
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
            <LuCheck size={13} aria-hidden="true" />
            {t('characters.saved')}
          </span>
        ) : null}
      </span>
      <div style={{ display: 'flex', gap: 8 }}>
        {hasDocument ? (
          <button
            type="button"
            onClick={onShowAll}
            aria-label={t('characters.allValues')}
            title={t('characters.allValues')}
            style={actionBtn}
          >
            <LuListTree size={16} />
          </button>
        ) : null}
        {hasDocument ? (
          <button
            type="button"
            onClick={onPrint}
            aria-label={t('characters.print')}
            title={t('characters.print')}
            style={actionBtn}
          >
            <LuPrinter size={16} />
          </button>
        ) : null}
        <button
          type="button"
          onClick={() => void onExport()}
          aria-label={t('characters.export')}
          title={t('characters.export')}
          style={actionBtn}
        >
          <LuDownload size={16} />
        </button>
        <SendButton
          subject={{ kind: 'character', id: character.id }}
          title={character.name || sheetName}
          style={actionBtn}
        />
      </div>
    </header>
  )
}
