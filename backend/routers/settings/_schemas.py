"""Pydantic schemas for the settings API."""
from typing import Literal, Optional
from pydantic import BaseModel, Field


class SettingsPatch(BaseModel):
    rescan_schedule_enabled: Optional[bool] = None
    rescan_schedule_interval: Optional[str] = None
    rescan_schedule_hour: Optional[int] = None
    rescan_schedule_minute: Optional[int] = None
    rescan_schedule_weekday: Optional[int] = None
    cleanup_on_rescan: Optional[bool] = None
    library_watch_enabled: Optional[bool] = None
    library_watch_mode: Optional[str] = None
    hide_library: Optional[bool] = None
    hide_armory: Optional[bool] = None
    hide_maps: Optional[bool] = None
    hide_tokens: Optional[bool] = None
    hide_audio: Optional[bool] = None
    hide_models: Optional[bool] = None
    hide_campaigns: Optional[bool] = None
    hide_armies: Optional[bool] = None
    hide_leagues: Optional[bool] = None
    # {category_slug: "gm"|"admin"} restricting whole categories app-wide
    # (issue #258). Validated in the handler against the unrestrictable list.
    restricted_categories: Optional[dict] = None
    show_stat_systems: Optional[bool] = None
    show_stat_books: Optional[bool] = None
    show_stat_pages: Optional[bool] = None
    show_stat_maps: Optional[bool] = None
    show_stat_tokens: Optional[bool] = None
    show_stat_audio: Optional[bool] = None
    show_stat_models: Optional[bool] = None
    show_stat_size: Optional[bool] = None
    show_stat_library_size: Optional[bool] = None
    # The default sidebar stats layout: up to 10 /api/stats fields, in order.
    sidebar_stats: Optional[list[str]] = None
    campaign_uploads_disabled: Optional[bool] = None
    campaign_upload_max_file_mb: Optional[int] = None
    campaign_upload_max_total_mb: Optional[int] = None
    password_auth_enabled: Optional[bool] = None
    guest_access_enabled: Optional[bool] = None
    # Share-link role defaults (issue #541). Admins always may share; these say
    # whether GMs and players may without a per-user override.
    share_links_role_gm: Optional[bool] = None
    share_links_role_player: Optional[bool] = None
    disable_folder_category_inference: Optional[bool] = None
    # Read maps/tokens/audio folders under books/ and armory/ into their
    # galleries too (issue #1008).
    book_folder_media_in_galleries: Optional[bool] = None
    custom_login_message_enabled: Optional[bool] = None
    custom_login_message: Optional[str] = None  # HTML (sanitized on save)
    # OIDC config
    oidc_enabled: Optional[bool] = None
    oidc_issuer_url: Optional[str] = None
    oidc_token_issuer: Optional[str] = None
    oidc_authorization_endpoint: Optional[str] = None
    oidc_token_endpoint: Optional[str] = None
    oidc_userinfo_endpoint: Optional[str] = None
    oidc_jwks_uri: Optional[str] = None
    oidc_end_session_endpoint: Optional[str] = None
    oidc_client_id: Optional[str] = None
    # Empty string is a no-op (form re-submits don't clobber); None is a no-op too.
    # Use a sentinel object {"clear": true} or send the literal string "__CLEAR__"
    # to wipe the secret. We accept "__CLEAR__" since it round-trips through JSON
    # without needing a separate field.
    oidc_client_secret: Optional[str] = None
    oidc_signing_alg: Optional[str] = None
    oidc_button_text: Optional[str] = None
    # Login-button appearance (issue #377): CSS hex colors and a px radius;
    # "" resets to the theme default. The icon has its own upload endpoint.
    oidc_button_bg_color: Optional[str] = None
    oidc_button_text_color: Optional[str] = None
    oidc_button_border_color: Optional[str] = None
    oidc_button_radius: Optional[str] = None
    oidc_groups_claim: Optional[str] = None
    # The group granting each role; "" resets it to admin / gm / player.
    oidc_admin_group: Optional[str] = None
    oidc_gm_group: Optional[str] = None
    oidc_player_group: Optional[str] = None
    oidc_permissions_claim: Optional[str] = None
    oidc_match_by: Optional[str] = None
    oidc_auto_launch: Optional[bool] = None
    oidc_auto_register: Optional[bool] = None



class LibraryWatchState(BaseModel):
    state: str
    detail: str

class SettingsResponse(BaseModel):
    """The full admin settings payload, as built by `services.app_settings.to_typed`.

    Every field is derived from the string-valued `app_settings` table through
    `_DEFAULTS`, so each one is always present and already coerced to its final
    type — none can come back null. The `*_env_locked` booleans say whether the
    matching field is pinned by an environment variable and so read-only in the
    admin UI.
    """

    rescan_schedule_enabled: bool
    rescan_schedule_interval: str
    rescan_schedule_hour: int
    rescan_schedule_minute: int
    rescan_schedule_weekday: int
    cleanup_on_rescan: bool
    # Watching the library for changes (issue #670). ``library_watch_state`` is
    # what the watcher last reported: {"state": watching|polling|off|unavailable,
    # "detail": why it is unavailable}.
    library_watch_enabled: bool
    library_watch_env_locked: bool
    library_watch_mode: str
    library_watch_mode_env_locked: bool
    library_watch_state: LibraryWatchState
    library_watch_poll_interval: int
    hide_library: bool = False
    hide_armory: bool = False
    hide_maps: bool
    hide_tokens: bool
    hide_audio: bool
    hide_models: bool
    hide_campaigns: bool
    hide_armies: bool
    hide_leagues: bool
    # Campaign file uploads: off altogether, and the limits in MB (0 = none).
    campaign_uploads_disabled: bool
    campaign_upload_max_file_mb: int
    campaign_upload_max_total_mb: int
    restricted_categories: dict
    show_stat_systems: bool
    show_stat_books: bool
    show_stat_pages: bool
    show_stat_maps: bool
    show_stat_tokens: bool
    show_stat_audio: bool
    show_stat_models: bool
    show_stat_size: bool
    show_stat_library_size: bool
    # The default sidebar stats layout. The show_stat_* flags above read as
    # whether their stat is in it.
    sidebar_stats: list[str] = Field(default_factory=list)
    password_auth_enabled: bool
    password_auth_env_locked: bool
    guest_access_enabled: bool
    guest_access_env_locked: bool
    # Share links (issue #541): whether they exist (SHARE_LINKS_ENABLED), and
    # whether GMs and players may create them by default.
    share_links_enabled: bool
    share_links_role_gm: bool
    share_links_role_player: bool
    disable_folder_category_inference: bool
    disable_folder_category_inference_env_locked: bool
    book_folder_media_in_galleries: bool
    book_folder_media_in_galleries_env_locked: bool
    custom_login_message_enabled: bool
    custom_login_message: str
    # OIDC config (`services.app_settings._oidc_to_typed`) — the client secret is never
    # returned, only whether one is set and how long it is.
    oidc_enabled: bool
    # Enabled AND has the issuer, client id and secret a sign-in needs.
    oidc_configured: bool
    oidc_issuer_url: str
    oidc_token_issuer: str
    oidc_authorization_endpoint: str
    oidc_token_endpoint: str
    oidc_userinfo_endpoint: str
    oidc_jwks_uri: str
    oidc_end_session_endpoint: str
    oidc_client_id: str
    oidc_signing_alg: str
    oidc_button_text: str
    oidc_button_bg_color: str
    oidc_button_text_color: str
    oidc_button_border_color: str
    oidc_button_radius: str
    # Relative URL of the normalized icon ("" when none), cache-busted by version.
    oidc_button_icon_url: str
    oidc_groups_claim: str
    oidc_admin_group: str
    oidc_gm_group: str
    oidc_player_group: str
    oidc_permissions_claim: str
    oidc_match_by: str
    oidc_auto_launch: bool
    oidc_auto_register: bool
    oidc_redirect_uri: str
    oidc_client_secret_set: bool
    oidc_client_secret_length: int
    oidc_issuer_url_env_locked: bool
    oidc_token_issuer_env_locked: bool
    oidc_authorization_endpoint_env_locked: bool
    oidc_token_endpoint_env_locked: bool
    oidc_userinfo_endpoint_env_locked: bool
    oidc_jwks_uri_env_locked: bool
    oidc_end_session_endpoint_env_locked: bool
    oidc_client_id_env_locked: bool
    oidc_signing_alg_env_locked: bool
    oidc_button_text_env_locked: bool
    oidc_button_bg_color_env_locked: bool
    oidc_button_text_color_env_locked: bool
    oidc_button_border_color_env_locked: bool
    oidc_button_radius_env_locked: bool
    oidc_button_icon_env_locked: bool
    oidc_groups_claim_env_locked: bool
    oidc_admin_group_env_locked: bool
    oidc_gm_group_env_locked: bool
    oidc_player_group_env_locked: bool
    oidc_permissions_claim_env_locked: bool
    oidc_match_by_env_locked: bool
    oidc_enabled_env_locked: bool
    oidc_auto_launch_env_locked: bool
    oidc_auto_register_env_locked: bool
    oidc_client_secret_env_locked: bool


class UISettingsResponse(BaseModel):
    """The visibility subset any authenticated user may read."""

    hide_library: bool = False
    hide_armory: bool = False
    hide_maps: bool
    hide_tokens: bool
    hide_audio: bool
    hide_models: bool
    hide_campaigns: bool
    hide_armies: bool
    hide_leagues: bool
    show_stat_systems: bool
    show_stat_books: bool
    show_stat_pages: bool
    show_stat_maps: bool
    show_stat_tokens: bool
    show_stat_audio: bool
    show_stat_models: bool
    show_stat_size: bool
    show_stat_library_size: bool
    # The default sidebar stats layout. The show_stat_* flags above read as
    # whether their stat is in it.
    sidebar_stats: list[str] = Field(default_factory=list)
    campaign_uploads_disabled: bool
    campaign_upload_max_file_mb: int
    campaign_upload_max_total_mb: int
    guest_access_enabled: bool
    api_keys_enabled: bool
    share_links_enabled: bool
    mcp_enabled: bool
    library_writable: bool


class FolderAccessRuleIn(BaseModel):
    """Restrict every book beneath a library folder (issue #772)."""

    path: str = Field(..., max_length=1000)
    level: Literal["gm", "admin"]


class FolderAccessRuleOut(BaseModel):
    path: str
    level: str
    # False once the folder is gone from disk (renamed or deleted outside the
    # file manager), so the admin can see a rule that no longer covers anything.
    exists: bool
    # How many books the rule currently covers.
    books: int


class FolderAccessRulesResponse(BaseModel):
    rules: list[FolderAccessRuleOut]


class FolderAccessStatusResponse(BaseModel):
    status: str
