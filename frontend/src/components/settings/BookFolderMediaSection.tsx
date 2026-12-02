import { useState, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { LuCircleCheck } from 'react-icons/lu'
import { settings as settingsApi } from '../../api'
import Spinner from '../Spinner'

/**
 * Settings → Library → Files & folders: read maps, tokens and audio kept in
 * folders under books/ and the armory into their galleries too (issue #1008).
 * Off by default; the files stay on their shelf either way, and the change
 * takes effect at the next library scan.
 */
export default function BookFolderMediaSection() {
  const { t } = useTranslation()
  const [enabled, setEnabled] = useState<boolean | null>(null)
  const [envLocked, setEnvLocked] = useState(false)
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    settingsApi
      .get()
      .then((d) => {
        setEnabled(!!d.book_folder_media_in_galleries)
        setEnvLocked(!!d.book_folder_media_in_galleries_env_locked)
      })
      .catch(() => {
        setEnabled(false)
        setEnvLocked(false)
      })
  }, [])

  const toggle = async () => {
    const next = !enabled
    setEnabled(next)
    setSaving(true)
    setError('')
    try {
      await settingsApi.patch({ book_folder_media_in_galleries: next })
      setSaved(true)
      setTimeout(() => setSaved(false), 2000)
    } catch (e) {
      // The box was ticked before the request; put it back to what is stored.
      setEnabled(!next)
      setError((e as Error | undefined)?.message || t('common.error'))
    } finally {
      setSaving(false)
    }
  }

  if (enabled === null) return <Spinner size={20} />

  return (
    <div style={{ marginBottom: 40 }}>
      <h3 style={{ fontSize: 18, fontWeight: 600, marginBottom: 6 }}>
        {t('appSettings.bookFolderMedia.title')}
      </h3>
      <p style={{ fontSize: 14, color: 'var(--text-dim)', marginBottom: 20, lineHeight: 1.6 }}>
        {t('appSettings.bookFolderMedia.description')}
      </p>

      <label
        htmlFor="book_folder_media_in_galleries"
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 12,
          cursor: envLocked ? 'not-allowed' : 'pointer',
          width: 'fit-content',
          opacity: envLocked ? 0.7 : 1,
        }}
      >
        <input
          id="book_folder_media_in_galleries"
          type="checkbox"
          checked={enabled}
          onChange={() => void toggle()}
          disabled={envLocked || saving}
          style={{
            width: 16,
            height: 16,
            cursor: envLocked ? 'not-allowed' : 'pointer',
            accentColor: 'var(--gold)',
          }}
        />
        <span style={{ fontSize: 14, color: 'var(--text)' }}>
          {t('appSettings.bookFolderMedia.enable')}
        </span>
        {saving && <Spinner size={13} />}
        {saved && <LuCircleCheck size={14} style={{ color: 'var(--green)' }} />}
      </label>

      {error && (
        <p role="alert" style={{ fontSize: 13, color: 'var(--danger)', marginTop: 8 }}>
          {error}
        </p>
      )}

      <p style={{ fontSize: 13, color: 'var(--text-muted)', marginTop: 12, lineHeight: 1.5 }}>
        {t('appSettings.bookFolderMedia.hint')}
      </p>

      {envLocked && (
        <div
          style={{
            marginTop: 12,
            padding: '10px 12px',
            borderRadius: 6,
            background: 'var(--bg-card)',
            border: '1px solid var(--border)',
            fontSize: 13,
            color: 'var(--text-dim)',
            lineHeight: 1.5,
          }}
        >
          {t('appSettings.bookFolderMedia.envLocked', {
            value: enabled ? 'true' : 'false',
          })}
        </div>
      )}
    </div>
  )
}
