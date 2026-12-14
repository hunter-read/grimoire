import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LuX, LuTrash2, LuRotateCcw, LuFileText, LuMap } from 'react-icons/lu'
import { campaigns, type Schema } from '../../../api'
import useDialogFocus from '../../../hooks/useDialogFocus'
import { formatDateTime, parseUtc } from '../../../utils/relativeTime'
import { CampaignIcon } from '../campaignIcons'
import { resolveIconColor } from '../iconColors'
import {
  backdrop,
  panel,
  closeBtn,
  scrollArea,
  row,
  rowDesc,
  emptyText,
  ghostBtn,
} from '../wikiTemplateStyles'

type TrashItem = Schema<'WikiTrashItemOut'>

interface WikiTrashModalProps {
  campaignId: string
  /** False on a locked or archived campaign: the trash can be read, not changed. */
  canWrite: boolean
  /** Called with a page once it is back in the wiki, to open it. */
  onRestored: (pageId: string) => void
  onClose: () => void
}

/**
 * The wiki's trash (issue #1091): the deleted pages this user could read, each
 * kept for 30 days. Whoever could delete a page - its author, mostly - can put
 * it back or delete it for good; everyone else just sees that it is there.
 */
export default function WikiTrashModal({
  campaignId,
  canWrite,
  onRestored,
  onClose,
}: WikiTrashModalProps) {
  const { t, i18n } = useTranslation()
  const dialogRef = useRef<HTMLDivElement>(null)
  useDialogFocus(dialogRef, { onClose })
  const [items, setItems] = useState<TrashItem[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [error, setError] = useState('')

  useEffect(() => {
    let ignore = false
    campaigns
      .wikiTrash(campaignId)
      .then((loaded) => {
        if (!ignore) setItems(loaded)
      })
      .catch(() => {
        if (!ignore) setFailed(true)
      })
    return () => {
      ignore = true
    }
  }, [campaignId])

  const when = (iso: string | null | undefined) => {
    const date = parseUtc(iso)
    return date ? formatDateTime(date, i18n.language) : ''
  }

  const act = async (item: TrashItem, action: 'restore' | 'purge') => {
    if (action === 'purge' && !confirm(t('wiki.trash.purgeConfirm', { title: item.title }))) return
    setBusyId(item.id)
    setError('')
    try {
      if (action === 'restore') await campaigns.restoreWikiTrash(campaignId, item.id)
      else await campaigns.purgeWikiTrash(campaignId, item.id)
    } catch (e) {
      setError((e as Error).message)
      setBusyId(null)
      return
    }
    setBusyId(null)
    if (action === 'restore') {
      onRestored(item.id)
      onClose()
    } else {
      setItems((prev) => (prev ?? []).filter((i) => i.id !== item.id))
    }
  }

  return (
    <div style={backdrop} onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="wiki-trash-title"
        aria-describedby="wiki-trash-hint"
        style={panel}
      >
        <button onClick={onClose} aria-label={t('common.close')} style={closeBtn}>
          <LuX size={18} />
        </button>
        <h2
          id="wiki-trash-title"
          style={{
            fontSize: 16,
            fontWeight: 600,
            margin: '0 32px 6px 0',
            display: 'flex',
            alignItems: 'center',
            gap: 8,
          }}
        >
          <LuTrash2 size={16} /> {t('wiki.trash.title')}
        </h2>
        <p id="wiki-trash-hint" style={{ ...emptyText, padding: '0 0 12px' }}>
          {t('wiki.trash.hint')}
        </p>
        {error && (
          <p role="alert" style={{ color: 'var(--danger)', fontSize: 13, margin: '0 0 8px' }}>
            {error}
          </p>
        )}
        <div style={scrollArea}>
          {failed ? (
            <p style={emptyText}>{t('wiki.trash.loadFailed')}</p>
          ) : !items ? (
            <p style={emptyText}>{t('common.loading')}</p>
          ) : items.length === 0 ? (
            <p style={emptyText}>{t('wiki.trash.empty')}</p>
          ) : (
            <ul
              style={{
                listStyle: 'none',
                margin: 0,
                padding: 0,
                display: 'flex',
                flexDirection: 'column',
                gap: 6,
              }}
            >
              {items.map((item) => (
                <li key={item.id} style={row}>
                  <CampaignIcon
                    name={item.icon}
                    fallback={item.page_type === 'map' ? LuMap : LuFileText}
                    size={16}
                    style={{ color: resolveIconColor(item.icon_color), flexShrink: 0 }}
                  />
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <span style={{ fontSize: 14 }}>{item.title}</span>
                    <span style={rowDesc}>
                      {item.deleted_by_name
                        ? t('wiki.trash.deletedBy', {
                            name: item.deleted_by_name,
                            date: when(item.deleted_at),
                          })
                        : t('wiki.trash.deletedOn', { date: when(item.deleted_at) })}
                      {' · '}
                      {t('wiki.trash.expires', { date: when(item.expires_at) })}
                    </span>
                  </div>
                  {canWrite && item.can_restore && (
                    <button
                      type="button"
                      style={ghostBtn}
                      disabled={busyId !== null}
                      onClick={() => void act(item, 'restore')}
                      aria-label={`${t('wiki.trash.restore')}: ${item.title}`}
                    >
                      <LuRotateCcw size={13} /> {t('wiki.trash.restore')}
                    </button>
                  )}
                  {canWrite && item.can_purge && (
                    <button
                      type="button"
                      style={{ ...ghostBtn, color: 'var(--danger)' }}
                      disabled={busyId !== null}
                      onClick={() => void act(item, 'purge')}
                      aria-label={`${t('wiki.trash.purge')}: ${item.title}`}
                      title={t('wiki.trash.purge')}
                    >
                      <LuTrash2 size={13} />
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  )
}
