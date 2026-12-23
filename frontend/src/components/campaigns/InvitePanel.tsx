import { useState, useEffect, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { LuUserPlus } from 'react-icons/lu'
import { campaigns, type Schema } from '../../api'
import Spinner from '../Spinner'

/** Lists campaign-eligible users not yet invited, with an invite action. */
export interface InvitePanelProps {
  campaignId: string
  /** Whether the viewer may invite somebody as a GM: the owner alone does. */
  canInviteGms?: boolean
  /** Somebody was invited. The panel stays open, as there is often another. */
  onInvited: () => void
}

export default function InvitePanel({
  campaignId,
  canInviteGms = false,
  onInvited,
}: InvitePanelProps) {
  const { t } = useTranslation()
  const [users, setUsers] = useState<Schema<'EligibleMemberOut'>[] | null>(null)
  const [loading, setLoading] = useState(false)
  const [query, setQuery] = useState('')
  const [asGm, setAsGm] = useState(false)
  // Read out, and shown in place of the row that has gone.
  const [announcement, setAnnouncement] = useState('')
  const [loadError, setLoadError] = useState('')

  useEffect(() => {
    campaigns
      .eligibleMembers(campaignId)
      .then(setUsers)
      .catch((e: unknown) => {
        // Say why the list is empty, rather than suggesting everyone is invited.
        setLoadError((e as Error | undefined)?.message || t('common.error'))
        setUsers([])
      })
  }, [campaignId, t])

  const invite = async (user: Schema<'EligibleMemberOut'>) => {
    setLoading(true)
    try {
      await campaigns.invite(campaignId, user.id, asGm ? 'gm' : 'player')
      setUsers((all) =>
        (all ?? []).map((u) => (u.id === user.id ? { ...u, already_invited: true } : u))
      )
      setAnnouncement(t('members.invited', { name: user.display_name || user.username }))
      onInvited()
    } catch (e) {
      alert((e as Error).message)
    } finally {
      setLoading(false)
    }
  }

  const uninvited = useMemo(() => (users ?? []).filter((u) => !u.already_invited), [users])

  const matches = useMemo(() => {
    const q = query.trim().toLowerCase()
    if (!q) return uninvited
    return uninvited.filter((u) =>
      `${u.display_name || ''} ${u.username || ''}`.toLowerCase().includes(q)
    )
  }, [uninvited, query])

  if (!users) return <Spinner size={16} />

  if (loadError) {
    return (
      <div role="alert" style={{ fontSize: 13, color: 'var(--danger)', padding: '8px 0' }}>
        {loadError}
      </div>
    )
  }

  const said = (
    <div role="status" style={{ fontSize: 13, color: 'var(--success)' }}>
      {announcement}
    </div>
  )

  if (uninvited.length === 0) {
    return (
      <div style={{ fontSize: 13, color: 'var(--text-muted)', padding: '8px 0' }}>
        {said}
        {t('members.allInvited')}
      </div>
    )
  }

  return (
    // Rendered inside an anchored popover, which supplies the padding and framing.
    <div style={{ display: 'flex', flexDirection: 'column', minHeight: 0 }}>
      <div style={{ fontSize: 13, color: 'var(--text-muted)', marginBottom: 8 }}>
        {t(canInviteGms ? 'members.inviteSomeone' : 'members.invitePlayer')}
      </div>

      {canInviteGms && (
        <label
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 6,
            fontSize: 13,
            color: 'var(--text-dim)',
            marginBottom: 8,
            cursor: 'pointer',
          }}
        >
          <input type="checkbox" checked={asGm} onChange={(e) => setAsGm(e.target.checked)} />
          {t('members.inviteAsGm')}
        </label>
      )}
      {said}

      {/* A search box only earns its space once the list is long enough to scroll. */}
      {uninvited.length > 5 && (
        <input
          type="search"
          autoComplete="off"
          aria-label={t('members.searchUsers')}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder={t('members.searchUsers')}
          style={{ marginBottom: 8, fontSize: 13, padding: '5px 8px' }}
        />
      )}

      {/* ~10 rows at 33px each, and never more than the viewport can show. */}
      <div style={{ maxHeight: 'min(330px, 60vh)', overflowY: 'auto' }}>
        {matches.length === 0 ? (
          <div style={{ fontSize: 13, color: 'var(--text-muted)', padding: '4px 0' }}>
            {t('members.noMatchingUsers')}
          </div>
        ) : (
          <ul role="list" className="card-list">
            {matches.map((u) => (
              <li
                key={u.id}
                style={{ display: 'flex', alignItems: 'center', gap: 10, padding: '6px 0' }}
              >
                <span style={{ flex: 1, fontSize: 14, minWidth: 0 }}>
                  {u.display_name || u.username}
                  <span style={{ fontSize: 12, color: 'var(--text-muted)', marginLeft: 6 }}>
                    {u.role}
                  </span>
                  {u.campaign_access === false && (
                    <span style={{ fontSize: 12, color: 'var(--danger)', marginLeft: 6 }}>
                      {t('campaigns.memberAccessDisabled')}
                    </span>
                  )}
                </span>
                <button
                  type="button"
                  onClick={() => void invite(u)}
                  // One per user: say who.
                  aria-label={t('a11y.campaign.inviteNamed', {
                    name: u.display_name || u.username,
                  })}
                  disabled={loading || u.campaign_access === false}
                  title={
                    u.campaign_access === false ? t('campaigns.accessDisabledHint') : undefined
                  }
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 5,
                    padding: '4px 10px',
                    background: 'var(--bg-deep)',
                    border: '1px solid var(--border)',
                    borderRadius: 6,
                    color: 'var(--text-dim)',
                    cursor: u.campaign_access === false ? 'not-allowed' : 'pointer',
                    opacity: u.campaign_access === false ? 0.5 : 1,
                    fontSize: 12,
                    flexShrink: 0,
                  }}
                >
                  <LuUserPlus size={12} /> {t('members.invite')}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
