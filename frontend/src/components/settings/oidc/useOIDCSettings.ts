import { useState, useEffect, useCallback, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import api, { settings as settingsApi } from '../../../api'
import { useOIDCDraft } from './useOIDCDraft'
import { errorMessage, field, type DiscoveryDoc, type SettingsPatch } from './oidcSettings'

// The "Saved" and "Copied" ticks clear themselves after a moment. Their
// timers are cancelled on unmount, so leaving the page mid-tick never sets
// state on a component that is gone.
function useLater() {
  const timersRef = useRef(new Set<ReturnType<typeof setTimeout>>())
  useEffect(() => {
    const timers = timersRef.current
    return () => timers.forEach((id) => clearTimeout(id))
  }, [])
  return useCallback((fn: () => void, ms: number) => {
    const id = setTimeout(() => {
      timersRef.current.delete(id)
      fn()
    }, ms)
    timersRef.current.add(id)
  }, [])
}

/**
 * The single sign-on settings form: its server data and draft, which field is
 * saving or was just saved, and the actions that save a field, autopopulate
 * from the provider's discovery document, set or clear the client secret, and
 * copy the redirect URI. Until the settings load, only the load state is
 * returned (`data` is null).
 */
export function useOIDCSettings() {
  const { t } = useTranslation()
  const later = useLater()
  const {
    data,
    setData,
    loadError,
    reload,
    draft,
    setDraft,
    secretDraft,
    setSecretDraft,
    acceptServer,
  } = useOIDCDraft()
  const [showSecret, setShowSecret] = useState(false)
  const [discovering, setDiscovering] = useState(false)
  const [discoverError, setDiscoverError] = useState('')
  const [savingField, setSavingField] = useState<string | null>(null)
  const [savedField, setSavedField] = useState<string | null>(null)
  const [error, setError] = useState('')
  const [redirectCopied, setRedirectCopied] = useState(false)
  // Said after Autopopulate fills fields, which change with no focus on them.
  const [discoverStatus, setDiscoverStatus] = useState('')
  // Saving or clearing the secret disables the button that was pressed; focus
  // goes back to the field instead of falling to <body>.
  const secretInputRef = useRef<HTMLInputElement>(null)

  if (!data) return { data: null, loadError, reload }

  const isLocked = (key: string) => !!field(data, `${key}_env_locked`)
  const text = (key: string) => (draft[key] as string | undefined) ?? ''

  const saveField = async (key: string, value: string | boolean) => {
    if (isLocked(key)) return
    setSavingField(key)
    setError('')
    try {
      const updated = await settingsApi.patch({ [key]: value } as SettingsPatch)
      acceptServer(updated, { [key]: value })
      setSavedField(key)
      later(() => setSavedField(null), 1800)
    } catch (e) {
      setError(errorMessage(e) || t('authSettings.oidc.saveFailed'))
    } finally {
      setSavingField(null)
    }
  }

  const handleStringBlur = (key: string) => {
    const v = text(key)
    if (v === ((field(data, key) as string | undefined) ?? '')) return
    void saveField(key, v)
  }

  const handleBoolToggle = (key: string) => {
    // One save per box at a time; see OIDCCheckboxRow for why it isn't disabled.
    if (savingField === key) return
    const next = !draft[key]
    setDraft((d) => ({ ...d, [key]: next }))
    void saveField(key, next)
  }

  const handleSelectChange = (key: string, value: string) => {
    setDraft((d) => ({ ...d, [key]: value }))
    void saveField(key, value)
  }

  const handleDiscover = async () => {
    const issuer = text('oidc_issuer_url').trim()
    if (!issuer) {
      setDiscoverError(t('authSettings.oidc.discoverNeedsIssuer'))
      return
    }
    setDiscovering(true)
    setDiscoverError('')
    setDiscoverStatus('')
    try {
      const doc = (await api.post('/auth/openid/discover', {
        issuer_url: issuer,
      })) as DiscoveryDoc
      const updates: Record<string, string> = {}
      // Always update oidc_issuer_url with the canonical issuer from the discovery
      // document — the token's `iss` claim must match this exactly, and IdPs
      // often return a different value than the URL the user typed (e.g. they
      // typed the full .well-known URL, or there's a trailing-slash difference).
      if (doc.issuer && !isLocked('oidc_issuer_url')) {
        updates['oidc_issuer_url'] = doc.issuer
      }
      // Populate empty fields; don't overwrite values the admin already set.
      const fillIfEmpty = (key: string, value: string | undefined) => {
        if (!value) return
        if (isLocked(key)) return
        if (text(key).trim()) return
        updates[key] = value
      }
      fillIfEmpty('oidc_token_issuer', doc.issuer)
      fillIfEmpty('oidc_authorization_endpoint', doc.authorization_endpoint)
      fillIfEmpty('oidc_token_endpoint', doc.token_endpoint)
      fillIfEmpty('oidc_userinfo_endpoint', doc.userinfo_endpoint)
      fillIfEmpty('oidc_jwks_uri', doc.jwks_uri)
      fillIfEmpty('oidc_end_session_endpoint', doc.end_session_endpoint)
      if (Object.keys(updates).length > 0) {
        const updated = await settingsApi.patch(updates as SettingsPatch)
        // Autopopulate's values replace what's in those fields, typed or not.
        acceptServer(updated, Object.fromEntries(Object.keys(updates).map((k) => [k, null])))
      }
      setDiscoverStatus(t('a11y.settingsAccess.discovered', { count: Object.keys(updates).length }))
    } catch (e) {
      setDiscoverError(errorMessage(e) || t('authSettings.oidc.discoverFailed'))
    } finally {
      setDiscovering(false)
    }
  }

  const handleSaveSecret = async () => {
    if (!secretDraft) return
    if (isLocked('oidc_client_secret')) return
    setSavingField('oidc_client_secret')
    setError('')
    try {
      const updated = await settingsApi.patch({ oidc_client_secret: secretDraft })
      setData(updated)
      setSecretDraft('')
      setSavedField('oidc_client_secret')
      later(() => setSavedField(null), 1800)
      secretInputRef.current?.focus()
    } catch (e) {
      setError(errorMessage(e) || t('authSettings.oidc.saveFailed'))
    } finally {
      setSavingField(null)
    }
  }

  const handleClearSecret = async () => {
    if (isLocked('oidc_client_secret')) return
    setSavingField('oidc_client_secret')
    setError('')
    try {
      const updated = await settingsApi.patch({ oidc_client_secret: '__CLEAR__' })
      setData(updated)
      // The Clear button goes away with the secret.
      secretInputRef.current?.focus()
    } catch (e) {
      setError(errorMessage(e) || t('authSettings.oidc.saveFailed'))
    } finally {
      setSavingField(null)
    }
  }

  const handleCopyRedirect = () => {
    // Only claim it was copied once it was; an insecure origin has no
    // clipboard, and the URL is on screen to select by hand.
    navigator.clipboard.writeText(data.oidc_redirect_uri).then(
      () => {
        setRedirectCopied(true)
        later(() => setRedirectCopied(false), 1500)
      },
      () => {}
    )
  }

  return {
    data,
    setData,
    loadError,
    reload,
    draft,
    setDraft,
    secretDraft,
    setSecretDraft,
    showSecret,
    setShowSecret,
    discovering,
    discoverError,
    discoverStatus,
    savingField,
    savedField,
    error,
    redirectCopied,
    secretInputRef,
    isLocked,
    text,
    handleStringBlur,
    handleBoolToggle,
    handleSelectChange,
    handleDiscover,
    handleSaveSecret,
    handleClearSecret,
    handleCopyRedirect,
  }
}

/** The loaded form, as the section's pieces receive it. */
export type OIDCForm = Extract<ReturnType<typeof useOIDCSettings>, { data: object }>
