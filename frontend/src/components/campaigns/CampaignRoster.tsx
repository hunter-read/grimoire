import { useRef, useState, type CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { LuUserCheck, LuUserPlus, LuUsers } from 'react-icons/lu'
import { campaigns, type Schema } from '../../api'
import AnchoredPopover from './AnchoredPopover'
import GuestPanel from './GuestPanel'
import InvitePanel from './InvitePanel'
import MemberRow from './MemberRow'
import usePeopleSearch, { memberText } from './usePeopleSearch'

type Member = Schema<'CampaignMemberOut'>

export interface CampaignRosterProps {
  campaign: Schema<'CampaignOut'> & { members: Member[] }
  viewerId?: string
  /** Whether the viewer runs the campaign, and it can be changed now. */
  canManage: boolean
  /** Whether they may also bring people in. */
  canAddPeople: boolean
  guestAccess: boolean
  /** Runs an action, showing a failure above the page. */
  runAction: (action: () => Promise<unknown>) => Promise<unknown>
  onChanged: () => void
  style?: CSSProperties
}

/** The people at a group campaign's table: its GMs, its players and its guests. */
export default function CampaignRoster({
  campaign,
  viewerId,
  canManage,
  canAddPeople,
  guestAccess,
  runAction,
  onChanged,
  style,
}: CampaignRosterProps) {
  const { t } = useTranslation()
  const [panel, setPanel] = useState<'invite' | 'guests' | null>(null)
  const inviteBtnRef = useRef<HTMLButtonElement>(null)
  const guestBtnRef = useRef<HTMLButtonElement>(null)
  const { shown, searching, search, noMatch } = usePeopleSearch(campaign.members, memberText)

  const nameOf = (userId: string) => {
    const member = campaign.members.find((m) => m.user_id === userId)
    return member?.display_name || member?.username || ''
  }

  // Asks first when given something to ask, then reloads what it changed.
  const change = (action: () => Promise<unknown>, question?: string) => {
    if (question && !confirm(question)) return
    void runAction(async () => {
      await action()
      onChanged()
    })
  }

  const groups = [
    {
      key: 'gm',
      title: t('campaignDetail.overview.gameMaster', { count: campaign.gms.length }),
      members: shown.filter((m) => m.role === 'gm'),
    },
    {
      key: 'players',
      title: t('campaignDetail.overview.players'),
      members: shown.filter((m) => m.role !== 'gm' && !m.is_guest),
    },
    { key: 'guests', title: t('guests.guests'), members: shown.filter((m) => m.is_guest) },
  ]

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
          <LuUsers size={15} /> {t('campaignDetail.overview.members')}
        </h2>
        {canManage && (
          <div style={{ display: 'flex', gap: 6 }}>
            {canAddPeople && (
              <button
                ref={inviteBtnRef}
                onClick={() => setPanel((p) => (p === 'invite' ? null : 'invite'))}
                aria-haspopup="dialog"
                aria-expanded={panel === 'invite'}
                style={ROSTER_BTN}
              >
                <LuUserPlus size={12} /> {t('campaignDetail.overview.invite')}
              </button>
            )}
            {guestAccess && (
              <button
                ref={guestBtnRef}
                onClick={() => setPanel((p) => (p === 'guests' ? null : 'guests'))}
                aria-haspopup="dialog"
                aria-expanded={panel === 'guests'}
                style={ROSTER_BTN}
              >
                <LuUserCheck size={12} /> {t('guests.guests')}
              </button>
            )}
          </div>
        )}
      </div>

      {/* Both panels float over the roster rather than pushing it down, so the
          player list stays put while you invite. */}
      {panel === 'invite' && canAddPeople && (
        <AnchoredPopover
          anchorRef={inviteBtnRef}
          onClose={() => setPanel(null)}
          label={t('campaignDetail.overview.invite')}
        >
          <InvitePanel
            campaignId={campaign.id}
            canInviteGms={campaign.viewer_is_owner}
            onInvited={onChanged}
          />
        </AnchoredPopover>
      )}
      {panel === 'guests' && canManage && guestAccess && (
        <AnchoredPopover
          anchorRef={guestBtnRef}
          width={380}
          onClose={() => setPanel(null)}
          label={t('guests.guests')}
        >
          <GuestPanel campaignId={campaign.id} canAdd={canAddPeople} onChanged={onChanged} />
        </AnchoredPopover>
      )}

      {search}
      <div style={{ overflowY: 'auto', flex: 1, marginRight: -8, paddingRight: 8 }}>
        {noMatch}
        {groups.map(({ key, title, members }) => {
          // Players are always headed, to say so when there are none yet.
          if (!members.length && (key !== 'players' || searching)) return null
          return (
            <section key={key} aria-label={title} style={{ marginBottom: 10 }}>
              <h3 style={GROUP_LABEL}>
                {title}
                {key !== 'gm' && ` (${members.length})`}
              </h3>
              {members.length === 0 ? (
                <div style={{ fontSize: 13, color: 'var(--text-muted)', paddingTop: 4 }}>
                  {t('campaignDetail.overview.noMembers')}
                </div>
              ) : (
                <ul role="list" className="card-list">
                  {members.map((m) => (
                    <li key={m.user_id}>
                      <MemberRow
                        member={m}
                        viewerIsOwner={campaign.viewer_is_owner}
                        severalGms={campaign.gms.length > 1}
                        canManage={canManage}
                        currentUserId={viewerId}
                        campaignId={campaign.id}
                        onRemove={(id) =>
                          change(
                            () => campaigns.removeMember(campaign.id, id),
                            // Name who is being removed: a bare "Delete?" doesn't say, and
                            // a screen reader user may not have the row in view.
                            t('a11y.campaign.removeMemberConfirm', { name: nameOf(id) })
                          )
                        }
                        onUpdateStatus={(id, status) =>
                          change(() => campaigns.updateMember(campaign.id, id, status))
                        }
                        onSetRole={(id, role) =>
                          change(
                            () => campaigns.setMemberRole(campaign.id, id, role),
                            t(
                              role === 'gm' ? 'members.makeGmConfirm' : 'members.makePlayerConfirm',
                              {
                                name: nameOf(id),
                              }
                            )
                          )
                        }
                        onTransfer={(id) =>
                          change(
                            () => campaigns.transfer(campaign.id, id),
                            t('members.makeOwnerConfirm', {
                              name: nameOf(id),
                              campaign: campaign.name,
                            })
                          )
                        }
                        onSetCharacterName={async (id, name) => {
                          await campaigns.setCharacterName(campaign.id, id, name)
                          onChanged()
                        }}
                        onMediaChanged={onChanged}
                      />
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )
        })}
      </div>
    </div>
  )
}

// The GMs / Players / Guests captions are h3s under the roster's h2, in the
// small-caps caption look rather than the global heading face.
const GROUP_LABEL: CSSProperties = {
  fontFamily: 'inherit',
  fontSize: 11,
  textTransform: 'uppercase',
  letterSpacing: '0.06em',
  color: 'var(--text-muted)',
  fontWeight: 600,
  margin: '4px 0 6px',
}

const ROSTER_BTN: CSSProperties = {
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
}
