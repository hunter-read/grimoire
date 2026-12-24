"""App-wide settings stored in ``app_settings``: defaults, reads, writes and env overrides.

The settings router, auth, OIDC, users, campaigns and backups all read these, so
they live below the routers rather than in the settings router's helpers.
"""
import json
import logging

from sqlalchemy.orm import Session

from .. import config, token_vault
from ..config import (
    ALLOW_PASSWORD_AUTHENTICATION_ENV,
    DISABLE_FOLDER_CATEGORY_INFERENCE_ENV,
    GUEST_ACCESS_ENABLED_ENV,
    OIDC_ENV,
    BASE_URL,
)
from ..library_watch import settings as library_watch_settings
from ..models import AppSetting
from . import sidebar_stats
from .oidc_button import current_icon, normalize_color, normalize_radius

logger = logging.getLogger("grimoire.oidc")


VALID_INTERVALS = ("hourly", "daily", "weekly")

_DEFAULTS = {
    "rescan_schedule_enabled": "false",
    "rescan_schedule_interval": "daily",
    "rescan_schedule_hour": "2",
    "rescan_schedule_minute": "0",
    "rescan_schedule_weekday": "0",  # 0=Mon … 6=Sun
    "cleanup_on_rescan": "false",
    # Rescan by itself when the library changes (issue #670); see library_watch.
    "library_watch_enabled": "true",
    "library_watch_mode": "auto",
    "hide_library": "false",
    "hide_armory": "false",
    "hide_maps": "false",
    "hide_tokens": "false",
    "hide_audio": "false",
    "hide_models": "false",
    "hide_campaigns": "false",
    "hide_armies": "false",
    "hide_leagues": "false",
    # Category → access-level map restricting whole categories app-wide (issue
    # #258), as a JSON object. "{}" means nothing is restricted by category.
    "restricted_categories": "{}",
    # Sidebar stats visibility (true = shown). Superseded by sidebar_stats once
    # an admin saves a layout; until then the default layout is built from these.
    "show_stat_systems": "true",
    "show_stat_books": "false",
    "show_stat_pages": "true",
    "show_stat_maps": "false",
    "show_stat_tokens": "false",
    "show_stat_audio": "false",
    "show_stat_models": "false",
    "show_stat_size": "true",
    "show_stat_library_size": "false",
    # The default sidebar stats layout, a JSON array of /api/stats fields in
    # order; "" = not saved yet. See services/sidebar_stats.py.
    "sidebar_stats": "",
    "password_auth_enabled": "true",
    # Whether GMs/admins may create guest invite codes for their campaigns.
    "guest_access_enabled": "false",
    # Share-link role defaults (issue #541); see services/share_links.py.
    "share_links_role_gm": "true",
    "share_links_role_player": "false",
    # When true, the indexer does not infer a book's category from its folder
    # names (books fall back to the neutral "uncategorized" category).
    "disable_folder_category_inference": "false",
    # When true, maps/tokens/audio folders inside books/ and armory/ feed their
    # galleries as well as the shelf (issue #1008).
    "book_folder_media_in_galleries": "false",
    "custom_login_message_enabled": "false",
    "custom_login_message": "",
    # OIDC — all stored as strings; "" means unset
    "oidc_enabled": "false",
    "oidc_issuer_url": "",
    "oidc_token_issuer": "",
    "oidc_authorization_endpoint": "",
    "oidc_token_endpoint": "",
    "oidc_userinfo_endpoint": "",
    "oidc_jwks_uri": "",
    "oidc_end_session_endpoint": "",
    "oidc_client_id": "",
    "oidc_client_secret": "",
    "oidc_signing_alg": "RS256",
    "oidc_button_text": "Sign in with SSO",
    # Login-button appearance (issue #377). "" = the theme's default look.
    "oidc_button_bg_color": "",
    "oidc_button_text_color": "",
    "oidc_button_border_color": "",
    "oidc_button_radius": "",
    # Content hash of the uploaded icon in BRANDING_DIR; "" = no icon.
    "oidc_button_icon": "",
    "oidc_groups_claim": "",
    # The group granting each role when the groups claim is set; exact names.
    "oidc_admin_group": "admin",
    "oidc_gm_group": "gm",
    "oidc_player_group": "player",
    "oidc_permissions_claim": "",
    "oidc_match_by": "none",  # none | email | username
    "oidc_auto_launch": "false",
    "oidc_auto_register": "false",
    # Campaign file uploads (admins are exempt from all three). 0 = unlimited.
    "campaign_uploads_disabled": "false",
    "campaign_upload_max_file_mb": "0",
    "campaign_upload_max_total_mb": "0",
}

VALID_MATCH_BY = ("none", "email", "username")
# ID tokens are verified against the provider's published keys (its JWKS), so
# only public-key algorithms can ever verify. HS256 was once offered too, but a
# shared-secret token can't be checked that way and never signed anyone in; a
# stored HS256 now fails each sign-in with a clear message until it is changed.
VALID_SIGNING_ALGS = ("RS256", "RS384", "RS512", "ES256", "ES384", "ES512", "PS256", "PS384", "PS512")
OIDC_STRING_FIELDS = (
    "oidc_issuer_url",
    "oidc_token_issuer",
    "oidc_authorization_endpoint",
    "oidc_token_endpoint",
    "oidc_userinfo_endpoint",
    "oidc_jwks_uri",
    "oidc_end_session_endpoint",
    "oidc_client_id",
    "oidc_signing_alg",
    "oidc_button_text",
    "oidc_button_bg_color",
    "oidc_button_text_color",
    "oidc_button_border_color",
    "oidc_button_radius",
    "oidc_groups_claim",
    "oidc_admin_group",
    "oidc_gm_group",
    "oidc_player_group",
    "oidc_permissions_claim",
    "oidc_match_by",
)
OIDC_BOOL_FIELDS = ("oidc_enabled", "oidc_auto_launch", "oidc_auto_register")
# Set through their own endpoints rather than the PATCH body, but env-lockable.
_OIDC_LOCKABLE_FIELDS = OIDC_STRING_FIELDS + OIDC_BOOL_FIELDS + (
    "oidc_client_secret",
    "oidc_button_icon",
)
OIDC_BUTTON_COLOR_FIELDS = (
    "oidc_button_bg_color",
    "oidc_button_text_color",
    "oidc_button_border_color",
)
OIDC_BUTTON_ICON_PATH = "/api/auth/openid/button-icon"


def _warn_invalid_button_env() -> None:
    """Log once at startup for env-pinned button styles that will be ignored."""
    for key in OIDC_BUTTON_COLOR_FIELDS:
        val = OIDC_ENV.get(key)
        if val is not None and normalize_color(val) is None:
            logger.warning("%s=%r is not a CSS hex color; ignoring it", key.upper(), val)
    radius = OIDC_ENV.get("oidc_button_radius")
    if radius is not None and normalize_radius(radius) is None:
        logger.warning("OIDC_BUTTON_RADIUS=%r is not an integer 0-40; ignoring it", radius)


_warn_invalid_button_env()


def _warn_unsupported_signing_alg_env() -> None:
    """Log at startup when OIDC_SIGNING_ALG pins an algorithm that can't verify."""
    alg = OIDC_ENV.get("oidc_signing_alg")
    if alg is not None and alg not in VALID_SIGNING_ALGS:
        logger.warning(
            "OIDC_SIGNING_ALG=%r is not supported, so single sign-on will fail; "
            "use one of %s",
            alg,
            ", ".join(VALID_SIGNING_ALGS),
        )


_warn_unsupported_signing_alg_env()


def get_raw(db: Session) -> dict:
    """Return all settings as a string dict, falling back to defaults."""
    rows = {r.key: r.value for r in db.query(AppSetting).all()}
    return {**_DEFAULTS, **rows}


def set_raw(db: Session, key: str, value: str) -> None:
    row = db.query(AppSetting).filter_by(key=key).first()
    if row:
        row.value = value
    else:
        db.add(AppSetting(key=key, value=value))


def campaign_uploads_to_typed(raw: dict) -> dict:
    """The campaign upload rules, for both settings responses. 0 = unlimited."""
    return {
        "campaign_uploads_disabled": raw["campaign_uploads_disabled"] == "true",
        "campaign_upload_max_file_mb": int(raw.get("campaign_upload_max_file_mb") or 0),
        "campaign_upload_max_total_mb": int(raw.get("campaign_upload_max_total_mb") or 0),
    }


def to_typed(raw: dict) -> dict:
    return {
        "rescan_schedule_enabled": raw["rescan_schedule_enabled"] == "true",
        "rescan_schedule_interval": raw["rescan_schedule_interval"],
        "rescan_schedule_hour": int(raw.get("rescan_schedule_hour", "2")),
        "rescan_schedule_minute": int(raw.get("rescan_schedule_minute", "0")),
        "rescan_schedule_weekday": int(raw.get("rescan_schedule_weekday", "0")),
        "cleanup_on_rescan": raw.get("cleanup_on_rescan", "false") == "true",
        **library_watch_settings.to_typed(raw),
        "hide_library": raw["hide_library"] == "true",
        "hide_armory": raw["hide_armory"] == "true",
        "hide_maps": raw["hide_maps"] == "true",
        "hide_tokens": raw["hide_tokens"] == "true",
        "hide_audio": raw["hide_audio"] == "true",
        "hide_models": raw["hide_models"] == "true",
        "hide_campaigns": raw["hide_campaigns"] == "true",
        "hide_armies": raw["hide_armies"] == "true",
        "hide_leagues": raw["hide_leagues"] == "true",
        **campaign_uploads_to_typed(raw),
        "restricted_categories": _restricted_categories_to_typed(raw),
        **sidebar_stats.legacy_flags(sidebar_stats.default_layout(raw)),
        "sidebar_stats": sidebar_stats.default_layout(raw),
        "password_auth_enabled": password_auth_effective(raw),
        "password_auth_env_locked": ALLOW_PASSWORD_AUTHENTICATION_ENV is not None,
        "guest_access_enabled": guest_access_effective(raw),
        "guest_access_env_locked": GUEST_ACCESS_ENABLED_ENV is not None,
        # Read at call time, so the switch is honoured however config is set.
        "share_links_enabled": config.SHARE_LINKS_ENABLED,
        "share_links_role_gm": raw.get("share_links_role_gm", "true") == "true",
        "share_links_role_player": raw.get("share_links_role_player", "false") == "true",
        "disable_folder_category_inference": disable_folder_category_inference_effective(raw),
        "disable_folder_category_inference_env_locked": (
            DISABLE_FOLDER_CATEGORY_INFERENCE_ENV is not None
        ),
        "book_folder_media_in_galleries": book_folder_media_effective(raw),
        "book_folder_media_in_galleries_env_locked": (
            config.BOOK_FOLDER_MEDIA_IN_GALLERIES_ENV is not None
        ),
        "custom_login_message_enabled": raw.get("custom_login_message_enabled", "false") == "true",
        "custom_login_message": raw.get("custom_login_message", ""),
        # OIDC
        **_oidc_to_typed(raw),
    }


def _restricted_categories_to_typed(raw: dict) -> dict:
    """Parse the stored category→level JSON for the settings response.

    Mirrors ``access_control.category_defaults``' forgiveness: a corrupt value
    reads as "nothing restricted" rather than failing the whole settings request
    and locking an admin out of the page they would fix it on.
    """
    try:
        parsed = json.loads(raw.get("restricted_categories", "{}") or "{}")
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _oidc_to_typed(raw: dict) -> dict:
    """Build the OIDC subset of the settings response.

    The client secret is never returned in plain text — only a boolean
    indicating whether one is set, plus the length of the stored value (so
    the UI can render the right number of bullet placeholders).
    """
    eff = oidc_effective(raw)
    secret = oidc_effective_client_secret(raw)
    locks = {f"{k}_env_locked": OIDC_ENV.get(k) is not None for k in _OIDC_LOCKABLE_FIELDS}
    return {
        **eff,
        "oidc_redirect_uri": oidc_redirect_uri(),
        "oidc_button_icon_url": oidc_button_icon_url(raw),
        "oidc_client_secret_set": bool(secret),
        "oidc_client_secret_length": len(secret) if secret else 0,
        "oidc_configured": oidc_is_configured(raw),
        **locks,
    }


def password_auth_effective(raw: dict) -> bool:
    """Return the effective password-auth setting, honoring the env override."""
    if ALLOW_PASSWORD_AUTHENTICATION_ENV is not None:
        return ALLOW_PASSWORD_AUTHENTICATION_ENV
    return raw.get("password_auth_enabled", "true") == "true"


def guest_access_effective(raw: dict) -> bool:
    """Return the effective guest-access setting, honoring the env override."""
    if GUEST_ACCESS_ENABLED_ENV is not None:
        return GUEST_ACCESS_ENABLED_ENV
    return raw.get("guest_access_enabled", "false") == "true"


def disable_folder_category_inference_effective(raw: dict) -> bool:
    """Return the effective folder-category-inference setting (True = disabled).

    Honors the DISABLE_FOLDER_CATEGORY_INFERENCE env override, falling back to
    the DB setting when the env var is unset.
    """
    if DISABLE_FOLDER_CATEGORY_INFERENCE_ENV is not None:
        return DISABLE_FOLDER_CATEGORY_INFERENCE_ENV
    return raw.get("disable_folder_category_inference", "false") == "true"


def book_folder_media_effective(raw: dict) -> bool:
    """Whether book folders feed the galleries: the env pin, else the DB setting."""
    if config.BOOK_FOLDER_MEDIA_IN_GALLERIES_ENV is not None:
        return config.BOOK_FOLDER_MEDIA_IN_GALLERIES_ENV
    return raw.get("book_folder_media_in_galleries", "false") == "true"


def oidc_effective(raw: dict) -> dict:
    """Return the effective OIDC config (env vars override DB values per field)."""

    def s(key: str) -> str:
        env_val = OIDC_ENV.get(key)
        if env_val is not None:
            return str(env_val)
        return raw.get(key, _DEFAULTS.get(key, ""))

    def b(key: str) -> bool:
        env_val = OIDC_ENV.get(key)
        if env_val is not None:
            return bool(env_val)
        return raw.get(key, _DEFAULTS.get(key, "false")) == "true"

    return {
        "oidc_enabled": b("oidc_enabled"),
        "oidc_issuer_url": s("oidc_issuer_url"),
        "oidc_token_issuer": s("oidc_token_issuer"),
        "oidc_authorization_endpoint": s("oidc_authorization_endpoint"),
        "oidc_token_endpoint": s("oidc_token_endpoint"),
        "oidc_userinfo_endpoint": s("oidc_userinfo_endpoint"),
        "oidc_jwks_uri": s("oidc_jwks_uri"),
        "oidc_end_session_endpoint": s("oidc_end_session_endpoint"),
        "oidc_client_id": s("oidc_client_id"),
        "oidc_signing_alg": s("oidc_signing_alg") or "RS256",
        "oidc_button_text": s("oidc_button_text") or "Sign in with SSO",
        # Re-validated on read so a bad env pin degrades to the default look.
        "oidc_button_bg_color": normalize_color(s("oidc_button_bg_color")) or "",
        "oidc_button_text_color": normalize_color(s("oidc_button_text_color")) or "",
        "oidc_button_border_color": normalize_color(s("oidc_button_border_color")) or "",
        "oidc_button_radius": normalize_radius(s("oidc_button_radius")) or "",
        "oidc_groups_claim": s("oidc_groups_claim"),
        # A blank name means the default group for that role.
        "oidc_admin_group": s("oidc_admin_group").strip() or "admin",
        "oidc_gm_group": s("oidc_gm_group").strip() or "gm",
        "oidc_player_group": s("oidc_player_group").strip() or "player",
        "oidc_permissions_claim": s("oidc_permissions_claim"),
        "oidc_match_by": s("oidc_match_by") or "none",
        "oidc_auto_launch": b("oidc_auto_launch"),
        "oidc_auto_register": b("oidc_auto_register"),
    }


# Sealed values already reported as unreadable, so a changed SECRET_KEY is
# logged once rather than on every login-page load.
_unreadable_secrets: set[str] = set()


def seal_client_secret(value: str) -> str:
    """The value to store for an OIDC client secret (see token_vault)."""
    return token_vault.seal_secret(value) if value else ""


def oidc_effective_client_secret(raw: dict) -> str:
    """Return the effective client secret. Never call from public-facing code.

    A stored secret is sealed under SECRET_KEY, so a database backup alone does
    not carry it. If it no longer unseals (SECRET_KEY changed since it was
    saved) it counts as unset - OIDC reads as not configured until an admin
    enters it again - and that is logged.
    """
    env_val = OIDC_ENV.get("oidc_client_secret")
    if env_val is not None:
        return env_val
    sealed = raw.get("oidc_client_secret", "") or ""
    if not sealed:
        return ""
    secret = token_vault.unseal_secret(sealed)
    if secret is None:
        if sealed not in _unreadable_secrets:
            _unreadable_secrets.add(sealed)
            logger.error(
                "The stored OIDC client secret cannot be decrypted - SECRET_KEY has "
                "changed since it was saved. OIDC sign-in is off until the secret is "
                "entered again in Settings > Authentication, or set OIDC_CLIENT_SECRET."
            )
        return ""
    return secret


def oidc_button_icon_url(raw: dict) -> str:
    """Relative URL of the effective login-button icon, or "" when there is none.

    The ``v`` query parameter is the icon's content hash, so the browser can
    cache it forever and still pick up a replacement immediately.
    """
    icon = current_icon(raw.get("oidc_button_icon", ""), OIDC_ENV.get("oidc_button_icon"))
    return f"{OIDC_BUTTON_ICON_PATH}?v={icon[1]}" if icon else ""


def oidc_redirect_uri() -> str:
    """The fixed callback URL for the OIDC flow.

    BASE_URL is used when set; otherwise the example placeholder is returned
    so the admin UI can show what to register at the IdP. The actual callback
    only works when BASE_URL points at the public origin.
    """
    if BASE_URL and BASE_URL != "http://localhost:9481":
        return f"{BASE_URL}/api/auth/openid/callback"
    return f"{BASE_URL}/api/auth/openid/callback"


def oidc_is_configured(raw: dict) -> bool:
    """True if OIDC has the minimum required fields to actually run a login."""
    eff = oidc_effective(raw)
    if not eff["oidc_enabled"]:
        return False
    if not eff["oidc_issuer_url"]:
        return False
    if not eff["oidc_client_id"]:
        return False
    if not oidc_effective_client_secret(raw):
        return False
    return True


def oidc_app_sign_in_enabled(raw: dict) -> bool:
    """Whether the desktop and mobile apps may sign in through the provider."""
    return config.OIDC_APP_SIGN_IN and oidc_is_configured(raw)
