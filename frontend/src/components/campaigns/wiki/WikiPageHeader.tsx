import { useTranslation } from 'react-i18next'
import {
  LuPencil,
  LuTrash2,
  LuArrowLeft,
  LuFileText,
  LuListMusic,
  LuEyeOff,
  LuEye,
  LuMap,
  LuHistory,
} from 'react-icons/lu'
import type { Schema } from '../../../api'
import type { AudioPlayerContextValue } from '../../../context/AudioPlayerContext'
import SendButton from '../../connectors/SendButton'
import IconPicker from '../IconPicker'
import { CampaignIcon } from '../campaignIcons'
import { resolveIconColor } from '../iconColors'
import VisibilityBadge from '../VisibilityBadge'
import VisibilityEditor from '../VisibilityEditor'
import { ghostBtn } from '../wikiShared'
import { extractAudioEmbedIds } from './wikiViewHelpers'
import { mobileBackBtn } from './wikiViewStyles'

type Campaign = Schema<'CampaignOut'>
type WikiPage = Schema<'WikiPageListItem'>
type WikiPageDetail = Schema<'WikiPageDetailOut'>

interface WikiPageHeaderProps {
  campaign: Campaign
  isOwner: boolean
  isMobile: boolean
  isSharedCampaign: boolean
  page: WikiPageDetail
  playQueue: AudioPlayerContextValue['playQueue']
  onBack: () => void
  onEdit: () => void
  /** Open the page's history of earlier versions. */
  onHistory: () => void
  toggleHidden: (p: Pick<WikiPage, 'id' | 'is_hidden'>) => Promise<void>
  handleDelete: () => Promise<void>
  changeIcon: (pageId: string, icon: string | null) => void
  changeIconColor: (pageId: string, iconColor: string | null) => void
  changeVisibility: (visibility: string) => void
  changeShares: (sharedIds: string[], writeIds: string[]) => Promise<void>
}

/**
 * The open note's title block (icon, title, Edit, visibility, author) and its
 * actions (play all, history, send, hide, delete). On mobile the actions share a toolbar row
 * with the "Pages" back button above the title; on desktop they sit to the
 * title's right.
 */
export default function WikiPageHeader({
  campaign,
  isOwner,
  isMobile,
  isSharedCampaign,
  page,
  playQueue,
  onBack,
  onEdit,
  onHistory,
  toggleHidden,
  handleDelete,
  changeIcon,
  changeIconColor,
  changeVisibility,
  changeShares,
}: WikiPageHeaderProps) {
  const { t } = useTranslation()
  const audioIds = extractAudioEmbedIds(page.body)
  // Edit lives down in the metadata row beside the visibility
  // control, so this group is the "get this page out of my way"
  // pair: hide, then delete. They sit together because they answer
  // the same question and differ only in scope — hiding affects
  // only you and is offered on every page, while deleting is
  // author-only and sends the page to the trash. Hide comes first so
  // the always-available action is the one nearest the cursor.
  //
  // History sits before them: anyone who can read the page can read
  // its earlier versions, so the group always holds something.
  const actionButtons = (
    <div style={{ display: 'flex', gap: 8, flexShrink: 0 }}>
      {audioIds.length > 0 && (
        <button
          onClick={() => playQueue(audioIds.map((id) => ({ id })))}
          style={ghostBtn}
          title={t('audio.playAll')}
        >
          <LuListMusic size={13} /> {t('audio.playAll')}
        </button>
      )}
      <button
        onClick={onHistory}
        aria-label={t('wiki.history.open')}
        title={t('wiki.history.open')}
        style={ghostBtn}
      >
        <LuHistory size={13} />
      </button>
      {/* A handout on another service, GM secrets left out. */}
      <SendButton
        subject={{ kind: 'handout', id: page.id, campaignId: campaign.id }}
        title={page.title}
        style={ghostBtn}
        size={13}
        notice={page.visibility !== 'group' ? t('connectors.send.privatePage') : undefined}
      />
      {/* Hiding is per-user, so it is offered on every page — but
          only where there are other people's notes to hide. */}
      {isSharedCampaign && (
        <button
          onClick={() => void toggleHidden(page)}
          title={t(page.is_hidden ? 'wiki.unhideTitle' : 'wiki.hideTitle')}
          style={ghostBtn}
        >
          {page.is_hidden ? <LuEye size={13} /> : <LuEyeOff size={13} />}{' '}
          {t(page.is_hidden ? 'wiki.unhide' : 'wiki.hide')}
        </button>
      )}
      {page.can_delete && (
        <button
          onClick={() => void handleDelete()}
          aria-label={`${t('common.delete')}: ${page.title}`}
          title={t('common.delete')}
          style={{ ...ghostBtn, color: 'var(--danger)' }}
        >
          <LuTrash2 size={13} />
        </button>
      )}
    </div>
  )
  const titleBlock = (
    <div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, margin: '0 0 6px' }}>
        {page.can_edit ? (
          <IconPicker
            value={page.icon}
            onChange={(icon) => changeIcon(page.id, icon)}
            color={page.icon_color}
            onColorChange={(c) => changeIconColor(page.id, c)}
            fallback={
              page.page_type === 'map' ? (
                <LuMap size={20} aria-hidden="true" />
              ) : (
                <LuFileText size={20} aria-hidden="true" />
              )
            }
            ariaLabel={t('wiki.iconLabel')}
            compact
            size={20}
          />
        ) : (
          <CampaignIcon
            name={page.icon}
            fallback={page.page_type === 'map' ? LuMap : LuFileText}
            size={20}
            style={{ color: resolveIconColor(page.icon_color) }}
          />
        )}
        <h2 style={{ fontSize: 22, fontWeight: 700, margin: 0 }}>{page.title}</h2>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
        {/* Edit sits to the left of the permission control, so the
            two controls that act on this page are adjacent. */}
        {page.can_edit && (
          <button onClick={onEdit} style={ghostBtn}>
            <LuPencil size={13} /> {t('common.edit')}
          </button>
        )}
        {/* Only the author may reclassify (or the GM, once the author
            is gone); everyone else sees the level as a plain badge.
            Neither appears in a personal campaign, which has no
            audience to classify against. */}
        {isSharedCampaign &&
          (page.can_classify ? (
            <VisibilityEditor
              campaign={campaign}
              isOwner={isOwner}
              page={page}
              onSetVisibility={changeVisibility}
              onSetShares={(read, write) => void changeShares(read, write)}
            />
          ) : (
            <VisibilityBadge visibility={page.visibility} authorIsGm={!isOwner} />
          ))}
        {page.created_by_name && (
          <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            {t('wiki.byAuthor', { name: page.created_by_name })}
          </span>
        )}
      </div>
    </div>
  )

  // Mobile: a single toolbar row (← Pages | actions) above the title,
  // so the title gets the full width on the line below.
  if (isMobile) {
    return (
      <>
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 8,
            marginBottom: 12,
          }}
        >
          <button onClick={onBack} style={mobileBackBtn}>
            <LuArrowLeft size={14} /> {t('wiki.backToPages')}
          </button>
          {actionButtons}
        </div>
        <div style={{ marginBottom: 12 }}>{titleBlock}</div>
      </>
    )
  }

  // Desktop: title block on the left, actions on the right.
  return (
    <div
      style={{
        display: 'flex',
        alignItems: 'flex-start',
        justifyContent: 'space-between',
        gap: 12,
        marginBottom: 12,
      }}
    >
      {titleBlock}
      {actionButtons}
    </div>
  )
}
