"""User account, bookmark, and favorite models."""
import datetime
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, validates

from .. import token_vault
from ..sql_functions import fold_text

from .base import Base, _utcnow, _uuid


class User(Base):
    """An authenticated user of the library."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    username: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    # ``username`` as sign-in compares it: NFKC + full Unicode case folding
    # (``sql_functions.fold_text``). Stored rather than computed in SQL because
    # neither SQLite's nor PostgreSQL's lower() folds the way Python does
    # ("Straße" / "STRASSE"). Kept in step by ``_fold_username`` below.
    username_folded: Mapped[Optional[str]] = mapped_column(String(400), nullable=True, index=True)
    display_name: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(254), nullable=True, unique=True, index=True)
    hashed_password: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    role: Mapped[Optional[str]] = mapped_column(String(20), default="player")
    # A guest is a lightweight, code-only account (no password/OIDC) scoped to a
    # single campaign they were invited to. role is also "guest"; this flag keeps
    # them out of the invitable-user pool and the user admin list.
    is_guest: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    # Which side of the app a guest belongs to, for good: ``ttrpg`` (invited to
    # a campaign - campaigns and characters) or ``wargame`` (invited to a league
    # - leagues and armies). Never both. NULL for a full account, and read as
    # ``ttrpg`` for a guest made before leagues had guests. See
    # ``backend.auth.guest_scope``.
    guest_scope: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    # A league guest's sign-in code, stored like a campaign guest's (see
    # ``CampaignMember.guest_code``) but on the account rather than a
    # membership: a league guest keeps signing in to reach their own armies
    # after the league they were invited to is gone. Campaign guests leave
    # these NULL. Read and set it through ``guest_code``.
    guest_code_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, unique=True, index=True)
    guest_code_sealed: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    allow_explicit: Mapped[Optional[bool]] = mapped_column(Boolean, default=True)
    # Set when explicit content was turned off for the user rather than by
    # them - an admin, the seed file or the identity provider - so the user
    # cannot turn it back on. Turning it on from any of those clears it, and a
    # user may still turn it off for themselves at any time.
    explicit_locked: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    # Whether the user may create campaigns, be added to new campaigns, and manage
    # campaign content. Disabling it preserves existing campaigns but locks the user
    # out of all campaign writes. NULL is treated as enabled.
    campaign_access: Mapped[Optional[bool]] = mapped_column(Boolean, default=True)
    # Whether the user may create and use API keys (issue #489). Off unless an
    # admin (or the OIDC permissions claim) turns it on; admins always may.
    api_keys_enabled: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    # Per-user override for creating share links (issue #541). NULL follows the
    # user's role (admins and, by default, GMs may; players only when an admin
    # allows the role); True/False grants or denies it regardless of role. See
    # ``backend/services/share_links/__init__.py``.
    share_links_enabled: Mapped[Optional[bool]] = mapped_column(Boolean, nullable=True, default=None)
    # The OPDS feed token, never stored as itself (issue #583): `_hash` is what
    # feed requests are matched on and `_sealed` the token encrypted so the
    # owner can copy the feed URL again. Both need SECRET_KEY, which backups do
    # not contain. See backend/token_vault.py.
    opds_token_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, unique=True, index=True)
    opds_token_sealed: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Revocable per-user token authenticating the campaign calendar (ICS) feeds,
    # stored like the OPDS token. Deliberately separate from it and from the
    # JWT: calendar apps can only carry credentials in the URL, so this grants
    # read access to schedule data alone and can be rotated without touching
    # login or OPDS.
    calendar_token_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, unique=True, index=True)
    calendar_token_sealed: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    oidc_subject: Mapped[Optional[str]] = mapped_column(String(255), nullable=True, unique=True, index=True)
    # The ``iss`` of the provider the account was linked through: sign-in
    # matches the subject only together with it (migration 0090).
    oidc_issuer: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    # Appearance for the default app mode (Grimoire). `theme_mode` is
    # light/dark/system; `theme_id` names an installed UserTheme, or is null for
    # the built-in palette. Stored per user so the choice follows them between
    # browsers and devices — the client also mirrors it to localStorage so the
    # first paint needs no round trip.
    theme_mode: Mapped[Optional[str]] = mapped_column(String(10), nullable=True)
    theme_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    # The same pair for every *other* app mode, as {app_mode: {mode, theme_id}}.
    # A JSON column rather than two more columns per app mode: the list of modes
    # will grow, and Grimoire's own choice stays in its original columns so
    # nothing has to be migrated or read two ways.
    theme_by_mode: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, default=dict)
    # The library stats this user's sidebar shows, in order: a list of up to 10
    # /api/stats fields. NULL follows the admin's default (the sidebar_stats app
    # setting); see backend/services/sidebar_stats.py.
    sidebar_stats: Mapped[Optional[list[str]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)
    # Shown on the admin users list (issue #576). `last_login_at` is set when a
    # session opens; `last_active_at` also moves on every token refresh and on
    # API-key use, throttled - see backend/services/user_activity.py. Access
    # tokens are checked without touching the database, so "active" is only as
    # fine-grained as ACCESS_TOKEN_EXPIRE_MINUTES. NULL means never.
    last_login_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)
    last_active_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)

    @validates("username")
    def _fold_username(self, key: str, value: Optional[str]) -> Optional[str]:
        self.username_folded = fold_text(value)
        return value

    @property
    def guest_code(self) -> Optional[str]:
        """A league guest's sign-in code, or None (also when SECRET_KEY has changed)."""
        return token_vault.unseal(self.guest_code_sealed)

    @guest_code.setter
    def guest_code(self, code: Optional[str]) -> None:
        self.guest_code_hash = token_vault.lookup_hash(code) if code else None
        self.guest_code_sealed = token_vault.seal(code) if code else None


class AuthSession(Base):
    """One login session, and the unit of revocation.

    Access tokens are short-lived and stateless (checked by signature and
    ``exp`` alone, so the hot path stays a pure signature check with no database
    round trip). Everything revocable hangs off this row instead: the refresh
    token is only usable while its session is live, so revoking a row kills the
    session within at most one access-token lifetime.

    ``refresh_token_hash`` stores a SHA-256 of the refresh token rather than the
    token itself — a leaked database backup then yields no usable sessions. The
    token is rotated on every refresh, so the hash changes each time.

    ``previous_token_hash`` supports one-time reuse detection: if a
    refresh token that was already exchanged comes back, the session is treated
    as stolen and revoked outright rather than merely refused.
    """

    __tablename__ = "auth_sessions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    refresh_token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    # The immediately-previous refresh token, kept only to recognise a replay of
    # the token this one replaced. Cleared once the session is revoked.
    previous_token_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, index=True)
    # How the session was created: "password", "guest", or "oidc". Shown in the
    # session list so a user can tell an SSO login from a local one.
    origin: Mapped[Optional[str]] = mapped_column(String(20), default="password")
    # Best-effort client description for the session list. Truncated on write —
    # a User-Agent is attacker-controlled and must never be stored unbounded.
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    ip_address: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)
    last_used_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)
    expires_at: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, nullable=True)

    __table_args__ = (Index("ix_auth_sessions_user_revoked", "user_id", "revoked_at"),)


class Bookmark(Base):
    """Per-user bookmarks within a book — either a page or a text selection."""

    __tablename__ = "bookmarks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    book_id: Mapped[str] = mapped_column(String(36), ForeignKey("books.id"), nullable=False)
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    label: Mapped[Optional[str]] = mapped_column(String(255), default="")
    notes: Mapped[Optional[str]] = mapped_column(Text, default="")
    selected_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)

    __table_args__ = (Index("ix_bookmarks_user_book", "user_id", "book_id"),)


class Favorite(Base):
    """Per-user favorites across books, maps, and tokens."""

    __tablename__ = "favorites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False)
    item_type: Mapped[str] = mapped_column(String(20), nullable=False)
    item_id: Mapped[str] = mapped_column(String(36), nullable=False)
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)

    __table_args__ = (UniqueConstraint("user_id", "item_type", "item_id"),)


class SavedFilter(Base):
    """A named, per-user saved sort/filter preset for a library scope.

    ``scope`` is one of the browsable content areas (systems/books, their
    Armory twins armory-systems/armory-books, maps/tokens/audio/models). ``state`` holds the serialized sort/filter object the UI applies.
    At most one filter per (user, scope) may have ``is_default`` set — it is the
    view the user lands on. The (user, scope, name) uniqueness prevents dupes.
    """

    __tablename__ = "saved_filters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    scope: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    state: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, default=dict)
    is_default: Mapped[Optional[bool]] = mapped_column(Boolean, default=False)
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (UniqueConstraint("user_id", "scope", "name"),)


class Pin(Base):
    """A folder or game system one user keeps one click away.

    ``collection`` is the browse view it belongs to (systems/maps/tokens/audio/
    models). ``target`` is what it points at: a collection-relative folder path
    for the media galleries, a game system's id for systems. Pins are shown in
    the order they were made. Pointing at a path rather than a row keeps a pin
    working when a rescan replaces the rows inside its folder.
    """

    __tablename__ = "pins"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    collection: Mapped[str] = mapped_column(String(20), nullable=False)
    target: Mapped[str] = mapped_column(String(1000), nullable=False)
    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)

    __table_args__ = (UniqueConstraint("user_id", "collection", "target"),)


class UserTheme(Base):
    """A colour theme installed by one user, for that user only.

    Themes are per-user rather than server-wide: a theme is a small map of
    colour tokens, so a copy per user costs almost nothing, and it means one
    person's taste in a shared library never changes what anyone else sees.
    That is the opposite of add-ons (global, admin-installed) and closer to wiki
    templates, which are copied per campaign.

    A theme arrives one of two ways — downloaded from a community repository or
    written/pasted in the app — and ``source_id`` / ``source_url`` record the
    first of those so a downloaded theme can be traced back and updated later.
    Both are null for a theme the user authored.

    ``tokens`` holds the ``{name: colour}`` map. It is re-validated against the
    token allowlist on the way out as well as in, so a row edited directly in
    the database still cannot inject arbitrary CSS.
    """

    __tablename__ = "user_themes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"), nullable=False, index=True)
    # Stable identifier: the community id for a downloaded theme, or a slug
    # derived from the name for an authored one. Unique per user, so installing
    # the same theme twice updates it rather than duplicating it.
    theme_id: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    # The theme's primary colour mode — the one it is listed under, and the one
    # applied when it ships only one.
    mode: Mapped[Optional[str]] = mapped_column(String(10), default="dark")
    # Which app mode the theme was built for (grimoire/codex). A preference the
    # picker sorts by, not a restriction — the same theme may be used in either.
    app_mode: Mapped[Optional[str]] = mapped_column(String(20), default="grimoire")
    # {colour_mode: {token: colour}}. A theme that ships both a light and a dark
    # palette is one theme, so System mode can follow the OS without the user
    # having to install and switch between two entries.
    variants: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, default=dict)
    # The primary variant, duplicated. Rows written before `variants` existed
    # have only this, and it is what a single-mode theme applies either way.
    tokens: Mapped[Optional[dict[str, Any]]] = mapped_column(JSON, default=dict)

    source_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    source_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_version: Mapped[Optional[str]] = mapped_column(String(20), nullable=True)

    created_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow)
    updated_at: Mapped[Optional[datetime.datetime]] = mapped_column(DateTime, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (UniqueConstraint("user_id", "theme_id"),)
