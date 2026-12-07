import type { Schema } from '../../../api'

export type Settings = Schema<'SettingsResponse'>
export type SettingsPatch = Schema<'SettingsPatch'>
export type Draft = Record<string, string | boolean>

export interface DiscoveryDoc {
  issuer?: string
  authorization_endpoint?: string
  token_endpoint?: string
  userinfo_endpoint?: string
  jwks_uri?: string
  end_session_endpoint?: string
}

/** Read a settings field by name; the form addresses fields as strings. */
export const field = (data: Settings, key: string): unknown =>
  (data as unknown as Record<string, unknown>)[key]

export const errorMessage = (e: unknown): string => {
  const message = (e as { message?: unknown } | null)?.message
  return typeof message === 'string' ? message : ''
}

// ID tokens are verified against the provider's published keys, so only
// public-key algorithms are offered (the server refuses anything else).
export const SIGNING_ALGS = [
  'RS256',
  'RS384',
  'RS512',
  'ES256',
  'ES384',
  'ES512',
  'PS256',
  'PS384',
  'PS512',
]
export const MATCH_BY_OPTIONS = ['none', 'email', 'username']

export const STRING_FIELDS = [
  'oidc_issuer_url',
  'oidc_token_issuer',
  'oidc_authorization_endpoint',
  'oidc_token_endpoint',
  'oidc_userinfo_endpoint',
  'oidc_jwks_uri',
  'oidc_end_session_endpoint',
  'oidc_client_id',
  'oidc_signing_alg',
  'oidc_groups_claim',
  'oidc_admin_group',
  'oidc_gm_group',
  'oidc_player_group',
  'oidc_permissions_claim',
  'oidc_match_by',
]

export const BOOL_FIELDS = ['oidc_enabled', 'oidc_auto_launch', 'oidc_auto_register']

// A field's description: its "set by environment" note and its hint.
export const describedBy = (key: string, locked: boolean, hasHint: boolean) =>
  [locked && `${key}-locked`, hasHint && `${key}-hint`].filter(Boolean).join(' ') || undefined
