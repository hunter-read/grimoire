import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router-dom'
import {
  LuArrowLeft,
  LuArrowLeftRight,
  LuKeyboard,
  LuRefreshCw,
  LuTriangleAlert,
} from 'react-icons/lu'
import RescanButton from '../RescanButton'
import { ghostBtn, type Flash, type Pane, type SplitEdge } from './fileManagerShared'

export interface FileManagerHeaderProps {
  primary: Pane
  secondary: Pane
  /** The edge the second pane is pinned to, or null with one pane open. */
  split: SplitEdge | null
  /** True while an operation is in flight, which disables the toolbar. */
  busy: boolean
  /** The result banner, or null when there is nothing to report. */
  flash: Flash | null
  /** Move one pane's selection into the other pane's folder. */
  sendAcross: (from: Pane, to: Pane) => void
  refreshAll: () => void
  onShowShortcuts: () => void
}

/**
 * Everything above the file manager's panes: the way back to settings, the
 * title and its toolbar, the description, and the result banner.
 */
export default function FileManagerHeader({
  primary,
  secondary,
  split,
  busy,
  flash,
  sendAcross,
  refreshAll,
  onShowShortcuts,
}: FileManagerHeaderProps) {
  const { t } = useTranslation()
  const navigate = useNavigate()
  // Moving across writes at both ends. One entry that can go is enough: the move
  // takes what it can and says why the rest stayed, as it does for a drag.
  const canSend = (from: Pane, to: Pane) =>
    !!split && from.selected.size > 0 && to.writable && [...from.selected].some(from.canChange)

  return (
    <>
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, marginBottom: 6 }}>
        <button onClick={() => void navigate('/settings/maintenance')} style={ghostBtn}>
          <LuArrowLeft size={14} /> {t('files.backToSettings')}
        </button>
      </div>

      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 12,
          flexWrap: 'wrap',
          marginBottom: 4,
        }}
      >
        <h2 style={{ fontSize: 22, fontWeight: 600, margin: 0 }}>{t('files.title')}</h2>
        <div
          style={{
            marginLeft: 'auto',
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            flexWrap: 'wrap',
          }}
        >
          {canSend(primary, secondary) && (
            <button
              onClick={() => sendAcross(primary, secondary)}
              disabled={busy}
              style={ghostBtn}
              title={t('files.moveAcrossHint')}
            >
              <LuArrowLeftRight size={14} />{' '}
              {t('files.moveAcross', { count: primary.selected.size })}
            </button>
          )}
          {canSend(secondary, primary) && (
            <button
              onClick={() => sendAcross(secondary, primary)}
              disabled={busy}
              style={ghostBtn}
              title={t('files.moveAcrossHint')}
            >
              <LuArrowLeftRight size={14} />{' '}
              {t('files.moveAcross', { count: secondary.selected.size })}
            </button>
          )}
          <button onClick={refreshAll} style={ghostBtn} disabled={busy} title={t('files.refresh')}>
            <LuRefreshCw size={14} /> {t('files.refresh')}
          </button>
          {/* Refresh re-reads the folder listing; a rescan re-indexes what is on
              disk. Reorganising files is exactly when the index goes stale, so
              the two belong side by side. */}
          <RescanButton compact={false} label={t('files.rescanLibrary')} />
          {/* "?" opens this too, but a shortcut is no way to advertise
              shortcuts. */}
          <button
            onClick={() => onShowShortcuts()}
            style={ghostBtn}
            title={t('files.keyboardShortcuts')}
            data-testid="shortcuts-button"
          >
            <LuKeyboard size={14} /> {t('files.shortcuts')}
          </button>
        </div>
      </div>

      <p
        style={{
          fontSize: 13,
          color: 'var(--text-dim)',
          margin: '0 0 12px',
          lineHeight: 1.6,
          maxWidth: 900,
          flexShrink: 0,
        }}
      >
        {t('files.description')}
      </p>

      {flash && (
        <div
          role="status"
          style={{
            marginBottom: 12,
            padding: '10px 14px',
            borderRadius: 6,
            fontSize: 13,
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            flexShrink: 0,
            background: flash.tone === 'error' ? 'var(--danger-fill)' : 'var(--bg-card)',
            color:
              flash.tone === 'error'
                ? 'var(--danger)'
                : flash.tone === 'warn'
                  ? 'var(--warning)'
                  : 'var(--success)',
          }}
        >
          {flash.tone !== 'ok' && <LuTriangleAlert size={14} />}
          {flash.text}
        </div>
      )}
    </>
  )
}
