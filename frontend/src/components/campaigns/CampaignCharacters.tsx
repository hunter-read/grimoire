import { useCallback, useEffect, useRef, useState } from 'react'
import type { CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { LuPlus, LuSwords } from 'react-icons/lu'
import { characters as charactersApi } from '../../api'
import Spinner from '../Spinner'
import AnchoredPopover from './AnchoredPopover'
import AttachCharacterPicker from './AttachCharacterPicker'
import CharacterToken from './CharacterToken'
import CampaignCharacterGroup from './CampaignCharacterGroup'
import { groupByOwner } from './campaignCharacterGroups'
import type { CampaignCharacter, OwnerGroup } from './campaignCharacterGroups'
import usePeopleSearch from './usePeopleSearch'

// A player is found by the characters they play as well as by name.
const groupText = (group: OwnerGroup) =>
  [group.name, ...[...group.active, ...group.inactive].map((c) => c.name || '')].join(' ')

interface Props {
  campaignId: string
  /** Whoever runs the campaign: its GMs, or the player of a personal one. */
  gmIds?: readonly string[]
  viewerId?: string | null
  /** Whether the viewer may bring one of their own characters to the table. */
  canAdd: boolean
  /** The card's frame, so the page lays it out like its other cards. */
  style?: CSSProperties
  /**
   * A personal campaign's owner token. The owner has no membership, so their
   * token is kept on the campaign, and this card - where their characters
   * are - is where it shows.
   */
  ownerToken?: {
    name: string
    hasToken: boolean
    canEdit: boolean
    tokenEditable?: boolean
    onChanged?: () => void
  }
}

/**
 * The characters played in a campaign, grouped under their players (issue #562).
 *
 * A character joins a campaign from its own sheet, or from here. The GM's own
 * sheets - NPCs, or a solo game's party - sit with everyone else's, so a
 * GM-only campaign has somewhere to keep them. Each player's retired and fallen
 * characters fold away under the one they play now.
 *
 * Nothing renders for a viewer who has no characters to see and none to add.
 */
export default function CampaignCharacters({
  campaignId,
  gmIds,
  viewerId,
  canAdd,
  style,
  ownerToken,
}: Props) {
  const { t } = useTranslation()
  const [characters, setCharacters] = useState<CampaignCharacter[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const addBtnRef = useRef<HTMLButtonElement>(null)

  const load = useCallback(() => {
    charactersApi
      .list({ campaign_id: campaignId })
      .then((result) => {
        setCharacters(result.characters || [])
        setError(null)
      })
      .catch((e: Error) => setError(e.message))
  }, [campaignId])

  useEffect(() => {
    load()
  }, [load])

  const closePicker = useCallback(() => setAdding(false), [])
  const groups = groupByOwner(characters || [], { gmIds, viewerId })
  const { shown, search, noMatch } = usePeopleSearch(groups, groupText, { maxWidth: 320 })

  if (characters === null && !error) {
    return canAdd ? (
      <div style={{ ...style, display: 'flex', justifyContent: 'center' }}>
        <Spinner size={20} />
      </div>
    ) : null
  }
  if (!error && characters?.length === 0 && !canAdd && !ownerToken?.hasToken) return null

  return (
    <div style={style}>
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          marginBottom: 14,
        }}
      >
        <h2
          style={{ fontSize: 15, fontWeight: 600, display: 'flex', alignItems: 'center', gap: 8 }}
        >
          <LuSwords size={15} aria-hidden="true" /> {t('campaignCharacters.title')}
        </h2>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
          {ownerToken && (ownerToken.hasToken || ownerToken.canEdit) ? (
            <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
              <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
                {t('campaignCharacters.yourToken')}
              </span>
              <CharacterToken
                campaignId={campaignId}
                memberId={null}
                name={ownerToken.name}
                hasToken={ownerToken.hasToken}
                tokenEditable={ownerToken.tokenEditable}
                canEdit={ownerToken.canEdit}
                onChanged={ownerToken.onChanged}
              />
            </div>
          ) : null}
          {canAdd ? (
            <button
              ref={addBtnRef}
              type="button"
              onClick={() => setAdding((open) => !open)}
              aria-haspopup="dialog"
              aria-expanded={adding}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 5,
                padding: '5px 10px',
                background: 'var(--bg-deep)',
                border: '1px solid var(--border)',
                borderRadius: 6,
                color: 'var(--text-dim)',
                cursor: 'pointer',
                fontSize: 12,
              }}
            >
              <LuPlus size={12} aria-hidden="true" /> {t('campaignCharacters.add')}
            </button>
          ) : null}
        </div>
      </div>

      {adding ? (
        <AnchoredPopover
          anchorRef={addBtnRef}
          onClose={closePicker}
          label={t('campaignCharacters.add')}
        >
          <AttachCharacterPicker
            campaignId={campaignId}
            onAttached={() => {
              setAdding(false)
              load()
            }}
          />
        </AnchoredPopover>
      ) : null}

      {error ? (
        <div role="alert" style={{ fontSize: 13, color: 'var(--danger)' }}>
          {error}
        </div>
      ) : groups.length === 0 ? (
        <div style={{ fontSize: 13, color: 'var(--text-muted)' }}>
          {t('campaignCharacters.empty')}
        </div>
      ) : (
        <>
          {search}
          {noMatch}
          {shown.map((group) => (
            <CampaignCharacterGroup
              key={group.userId}
              group={group}
              isViewer={!!viewerId && group.userId === viewerId}
            />
          ))}
        </>
      )}
    </div>
  )
}
