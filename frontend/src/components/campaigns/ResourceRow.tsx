import { useState, type CSSProperties, type DragEvent, type SyntheticEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useLocation } from 'react-router-dom'
import {
  LuBookOpen,
  LuTrash2,
  LuChevronRight,
  LuArrowUp,
  LuArrowDown,
  LuDownload,
  LuWand,
} from 'react-icons/lu'
import { campaigns, mediaUrl, type Schema } from '../../api'
import { TYPE_ICONS, RESOURCE_NAV, VISIBILITY_OPTIONS, selectStyle } from './resourcesShared'
import AudioPlayer from '../audio/AudioPlayer'
import NowPlayingIndicator from '../audio/NowPlayingIndicator'
import LazyImg from '../LazyImg'
import { useAudioPlayer } from '../../context/AudioPlayerContext'

/** A single linked campaign resource with owner controls (visibility, category, share). */
// `subtitle` is not part of LinkedResourceOut, so the API never sends it.
type Resource = Schema<'LinkedResourceOut'> & { subtitle?: string | null }

interface ResourceRowProps {
  campaignId: string
  resource: Resource
  isOwner: boolean
  isGmCampaign?: boolean | null
  members: Schema<'CampaignMemberOut'>[]
  categories: Schema<'CampaignCategoryOut'>[]
  onRemove: (resource: Resource) => void
  onSetVisibility: (resourceId: string, visibility: string) => void
  onSetShares: (resourceId: string, ids: string[]) => void
  onSetCategory: (resourceId: string, categoryId: string) => void
  onDragStart?: (e: DragEvent, resource: Resource) => void
  /**
   * Move this row one place up (-1) or down (1) in its group - the keyboard
   * way to do what dragging does. A direction that can't move is left out.
   */
  onMove?: (direction: -1 | 1) => void
  canMoveUp?: boolean
  canMoveDown?: boolean
}

export default function ResourceRow({
  campaignId,
  resource,
  isOwner,
  isGmCampaign,
  members,
  categories,
  onRemove,
  onSetVisibility,
  onSetShares,
  onSetCategory,
  onDragStart,
  onMove,
  canMoveUp = false,
  canMoveDown = false,
}: ResourceRowProps) {
  const { t } = useTranslation()
  const location = useLocation()
  const [hovered, setHovered] = useState(false)
  const { isCurrent, isPlayingId } = useAudioPlayer()
  const { Icon } = TYPE_ICONS[resource.resource_type] || { Icon: LuBookOpen }
  const isBook = resource.resource_type === 'book'
  const isFile = resource.resource_type === 'file'
  const isAudio = resource.resource_type === 'audio'
  const isImage = isFile && resource.is_image

  const isActiveTrack = isAudio && isCurrent(resource.resource_id)
  const isPlayingTrack = isAudio && isPlayingId(resource.resource_id)

  // Audio serves folder/embedded artwork from its own endpoint; other media use
  // the standard /<collection>/:id/thumbnail route.
  const thumbUrl = isImage
    ? campaigns.fileUrl(campaignId, resource.resource_id)
    : resource.has_thumbnail && isAudio
      ? mediaUrl(`/audio/${resource.resource_id}/artwork`, { size: 'thumb' })
      : resource.has_thumbnail && !isFile
        ? mediaUrl(
            `/${isBook ? 'books' : resource.resource_type + 's'}/${resource.resource_id}/thumbnail`
          )
        : null

  const stop = (e: SyntheticEvent) => e.stopPropagation()

  // Row 1 — title, a real link so middle click / ctrl-click opens the resource
  // in a new tab (issue #313). Uploaded files aren't app routes: they open in
  // their own tab on any click via a plain anchor.
  const titleStyle: CSSProperties = {
    display: 'flex',
    alignItems: 'center',
    gap: 6,
    cursor: 'pointer',
    minWidth: 0,
    color: 'inherit',
    textDecoration: 'none',
  }
  const name = resource.name || resource.resource_id
  // A file opens in a new tab, which a screen reader user should hear first.
  const titleLabel = isFile
    ? `${t('bookRow.openBook', { title: name })} ${t('a11y.opensInNewTab')}`
    : t('bookRow.openBook', { title: name })
  const titleContent = (
    <>
      <span
        style={{
          flex: 1,
          fontSize: 15,
          fontWeight: isActiveTrack ? 600 : 500,
          color: isActiveTrack ? 'var(--gold)' : undefined,
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
        }}
      >
        {resource.name || resource.resource_id}
      </span>
      {resource.subtitle && (
        <span style={{ fontSize: 12, color: 'var(--text-muted)', flexShrink: 0 }}>
          {resource.subtitle}
        </span>
      )}
      <LuChevronRight size={15} color="var(--text-muted)" style={{ flexShrink: 0 }} />
    </>
  )
  const titleLink = isFile ? (
    <a
      href={campaigns.fileUrl(campaignId, resource.resource_id)}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={titleLabel}
      style={titleStyle}
    >
      {titleContent}
    </a>
  ) : (
    <Link
      to={RESOURCE_NAV[resource.resource_type]?.(resource.resource_id) ?? '/'}
      // Must stay render-fresh — don't memoize this row (see CardLink).
      state={{ from: location.pathname }}
      aria-label={titleLabel}
      style={titleStyle}
    >
      {titleContent}
    </Link>
  )

  return (
    <div
      draggable={isOwner}
      onDragStart={(e) => onDragStart?.(e, resource)}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      aria-current={isActiveTrack ? 'true' : undefined}
      style={{
        display: 'flex',
        alignItems: 'stretch',
        gap: 10,
        padding: '10px 12px',
        background: hovered || isActiveTrack ? 'var(--bg-card-hover)' : 'var(--bg-card)',
        border: isActiveTrack ? '1px solid var(--gold-dim)' : '1px solid var(--border)',
        borderLeft: isActiveTrack ? '3px solid var(--gold)' : undefined,
        borderRadius: 8,
        transition: 'background 0.15s',
        marginBottom: 6,
        cursor: isOwner ? 'grab' : 'default',
      }}
    >
      <div
        style={{
          width: isBook ? 36 : 44,
          height: isBook ? 48 : 44,
          borderRadius: 4,
          overflow: 'hidden',
          flexShrink: 0,
          background: 'var(--bg-deep)',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
        }}
      >
        {thumbUrl ? (
          <LazyImg
            src={thumbUrl}
            alt=""
            fallback={<Icon size={16} color="var(--text-muted)" />}
            style={{ width: '100%', height: '100%', objectFit: 'cover' }}
          />
        ) : (
          <Icon size={16} color="var(--text-muted)" />
        )}
      </div>

      <div style={{ flex: 1, minWidth: 0, display: 'flex', flexDirection: 'column', gap: 6 }}>
        {isFile ? (
          // An uploaded file - a token from the editor, a handout - is often
          // wanted as a file rather than a tab (issue #946). An empty
          // `download` keeps the name the server sends.
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 }}>
            <div style={{ flex: 1, minWidth: 0 }}>{titleLink}</div>
            {/* A token made in the token editor reopens there, as it was,
                and saves back over this file (issue #948). */}
            {isOwner && resource.token_editable && (
              <Link
                to="/tokens/editor"
                state={{
                  campaignId,
                  fileId: resource.resource_id,
                  memberName: name,
                  saveAs: 'file',
                  recipe: { kind: 'file', targetId: resource.resource_id },
                }}
                onClick={stop}
                draggable={false}
                aria-label={t('a11y.campaign.editTokenNamed', { name })}
                title={t('a11y.campaign.editTokenNamed', { name })}
                style={downloadBtn}
              >
                <LuWand size={14} aria-hidden="true" />
              </Link>
            )}
            <a
              href={campaigns.fileUrl(campaignId, resource.resource_id)}
              download=""
              onClick={stop}
              draggable={false}
              aria-label={t('a11y.campaign.downloadNamed', { name })}
              title={t('a11y.campaign.downloadNamed', { name })}
              style={downloadBtn}
            >
              <LuDownload size={14} aria-hidden="true" />
            </a>
          </div>
        ) : (
          titleLink
        )}

        {/* Row 2 — options */}
        {isOwner ? (
          <div
            style={{ display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }}
            onClick={stop}
            role="presentation"
          >
            {isGmCampaign && (
              <select
                value={resource.visibility as string}
                onChange={(e) => onSetVisibility(resource.id, e.target.value)}
                aria-label={t('a11y.campaign.visibilityFor', { name })}
                style={{
                  ...selectStyle,
                  color: resource.visibility === 'public' ? 'var(--gold)' : 'var(--text-dim)',
                }}
              >
                {VISIBILITY_OPTIONS.map((v) => (
                  <option key={v} value={v}>
                    {t(`resources.vis_${v}`)}
                  </option>
                ))}
              </select>
            )}
            {categories?.length > 0 && (
              <select
                value={resource.category_id || ''}
                onChange={(e) => onSetCategory(resource.id, e.target.value)}
                aria-label={t('a11y.campaign.categoryFor', { name })}
                style={{ ...selectStyle, maxWidth: 150 }}
              >
                <option value="">{t('resources.typeGroup')}</option>
                {categories.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            )}
            {/* Shown on hover, and whenever one has keyboard focus. */}
            {onMove && canMoveUp && (
              <button
                type="button"
                data-move={`${resource.id}:-1`}
                onClick={() => onMove(-1)}
                aria-label={t('a11y.campaign.moveUp', { name })}
                title={t('a11y.campaign.moveUp', { name })}
                className="reveal-on-focus"
                style={{ ...moveBtn, opacity: hovered ? 1 : 0 }}
              >
                <LuArrowUp size={13} aria-hidden="true" />
              </button>
            )}
            {onMove && canMoveDown && (
              <button
                type="button"
                data-move={`${resource.id}:1`}
                onClick={() => onMove(1)}
                aria-label={t('a11y.campaign.moveDown', { name })}
                title={t('a11y.campaign.moveDown', { name })}
                className="reveal-on-focus"
                style={{ ...moveBtn, opacity: hovered ? 1 : 0 }}
              >
                <LuArrowDown size={13} aria-hidden="true" />
              </button>
            )}
            <button
              onClick={() => onRemove(resource)}
              aria-label={t('a11y.campaign.removeNamed', { name })}
              style={{
                background: 'none',
                border: 'none',
                cursor: 'pointer',
                color: 'var(--text-muted)',
                padding: 4,
                display: 'flex',
              }}
            >
              <LuTrash2 size={14} aria-hidden="true" />
            </button>
          </div>
        ) : (
          isGmCampaign && (
            <span style={{ fontSize: 11, color: 'var(--text-muted)' }}>
              {t(`resources.vis_${resource.visibility}`)}
            </span>
          )
        )}

        {/* Row 3 — private share checkboxes */}
        {isOwner && isGmCampaign && resource.visibility === 'private' && members.length > 0 && (
          <div
            onClick={stop}
            role="group"
            aria-label={t('a11y.campaign.shareWith', { name })}
            style={{ display: 'flex', flexWrap: 'wrap', gap: 10, marginTop: 2 }}
          >
            {members.map((m) => {
              const checked = (resource.shared_user_ids || []).includes(m.user_id)
              return (
                <label
                  key={m.user_id}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 4,
                    fontSize: 11,
                    color: 'var(--text-muted)',
                    cursor: 'pointer',
                  }}
                >
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={(e) => {
                      const next = e.target.checked
                        ? [...(resource.shared_user_ids || []), m.user_id]
                        : (resource.shared_user_ids || []).filter((id) => id !== m.user_id)
                      onSetShares(resource.id, next)
                    }}
                  />
                  {m.character_name || m.display_name || m.username}
                </label>
              )
            })}
          </div>
        )}
      </div>

      {isAudio && (
        <div
          onClick={stop}
          role="presentation"
          style={{ display: 'flex', alignItems: 'center', gap: 6, flexShrink: 0 }}
        >
          {/* No text state line in this row, so the indicator keeps its label. */}
          {isActiveTrack && <NowPlayingIndicator playing={isPlayingTrack} size={14} />}
          <AudioPlayer
            track={{
              id: resource.resource_id,
              title: resource.name,
              artwork: resource.has_thumbnail as boolean | undefined,
            }}
            showPlayNext
            size={34}
          />
        </div>
      )}
    </div>
  )
}

const downloadBtn: CSSProperties = {
  display: 'flex',
  flexShrink: 0,
  padding: 4,
  borderRadius: 4,
  color: 'var(--text-muted)',
}

const moveBtn: CSSProperties = {
  background: 'none',
  border: 'none',
  cursor: 'pointer',
  color: 'var(--text-muted)',
  padding: 4,
  display: 'flex',
}
