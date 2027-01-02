"""One-time migration of legacy session notes into the new wiki page model.

For each legacy SessionNote we roll any non-empty content into wiki pages:
  - GM internal content  -> a `gm` page
  - GM external content   -> a `group` page
  - each player's note    -> a `group` page authored by that player

Sessions whose notes are all empty are purged. Migrated SessionNote rows are
deleted afterward, which also makes this safe to run on every startup (a second
run finds nothing left to migrate). Handing a campaign on does the same for its
notes alone, while they are still the old owner's (``services/campaigns/ownership``).

Each page is held to what saving it in the wiki would allow: a title a
`[[link]]` can hold, a body within the page limit, and in a player's note any
`||` stored as literal text - only the GM's `||secrets||` are hidden.
"""

from typing import Any, Optional

from sqlalchemy.orm import Session

from .config import logger
from .services.campaigns.access import campaign_secrets
from .text.wiki_bodies import WIKI_BODY_MAX_LENGTH, escape_player_pipes
from .text.wikilinks import clean_title, slugify


def _unique_slug(db, WikiPage, campaign_id: str, base: str) -> str:
    slug = base
    n = 2
    while db.query(WikiPage).filter_by(campaign_id=campaign_id, slug=slug).first() is not None:
        slug = f"{base}-{n}"
        n += 1
    return slug


def _as_saved(secrets, body: Optional[str], author_id) -> str:
    """``body`` as the wiki would store it, saved by ``author_id``."""
    body = body or ""
    if secrets is None or author_id is None:
        return escape_player_pipes(body)
    return secrets.write("", body, author_id)


def migrate(db: Session) -> None:
    """Roll every legacy session note into wiki pages."""
    from .models import SessionNote

    sessions = db.query(SessionNote).all()
    if not sessions:
        return
    created = migrate_sessions(db, sessions)
    db.commit()
    logger.info(
        f"Wiki migration: rolled {created} page(s) from {len(sessions)} legacy session note(s)."
    )


def migrate_sessions(db: Session, sessions: list[Any]) -> int:
    """Roll ``sessions`` into wiki pages and delete them; returns how many pages
    that made. Does not commit."""
    from .models import (
        CampaignCategory,
        GMSessionNote,
        PlayerSessionNote,
        User,
        WikiPage,
    )

    if not sessions:
        return 0

    user_names = {u.id: (u.display_name or u.username) for u in db.query(User).all()}
    created = 0
    # Lazily-created "Session Notes" note-category per campaign.
    session_category: dict[str, str] = {}

    def _session_category_id(campaign_id):
        if campaign_id in session_category:
            return session_category[campaign_id]
        existing = (
            db.query(CampaignCategory)
            .filter_by(campaign_id=campaign_id, kind="note", name="Session Notes")
            .first()
        )
        if existing is None:
            existing = CampaignCategory(
                campaign_id=campaign_id, kind="note", name="Session Notes", sort_order=0
            )
            db.add(existing)
            db.flush()
        session_category[campaign_id] = existing.id
        return existing.id

    def _title_for(session, suffix=None):
        base = session.title.strip() if session.title else ""
        if not base:
            base = f"Session {session.session_date}" if session.session_date else "Session"
        return clean_title(f"{base} - {suffix}" if suffix else base) or "Session"

    def _add_page(campaign_id, title, body, visibility, created_by_id, session_date):
        nonlocal created
        body = body[:WIKI_BODY_MAX_LENGTH]
        slug = _unique_slug(db, WikiPage, campaign_id, slugify(title))
        db.add(
            WikiPage(
                campaign_id=campaign_id,
                title=title,
                slug=slug,
                body=body,
                visibility=visibility,
                page_type="session",
                session_date=session_date,
                created_by_id=created_by_id,
                category_id=_session_category_id(campaign_id),
            )
        )
        created += 1

    for s in sessions:
        gm_note = db.query(GMSessionNote).filter_by(session_id=s.id).first()
        player_notes = db.query(PlayerSessionNote).filter_by(session_id=s.id).all()

        owner_id = s.campaign.owner_id if s.campaign else None
        # Whose each `||secret||` is goes with it, as when it is saved in the wiki.
        secrets = campaign_secrets(db, s.campaign) if s.campaign else None

        if gm_note and (gm_note.internal_content or "").strip():
            _add_page(
                s.campaign_id,
                _title_for(s, "GM Notes"),
                _as_saved(secrets, gm_note.internal_content, owner_id),
                "gm",
                owner_id,
                s.session_date,
            )
        if gm_note and (gm_note.external_content or "").strip():
            _add_page(
                s.campaign_id,
                _title_for(s),
                _as_saved(secrets, gm_note.external_content, owner_id),
                "group",
                owner_id,
                s.session_date,
            )
        for pn in player_notes:
            if (pn.content or "").strip():
                author = user_names.get(pn.user_id, "Player")
                # The page is a shared one a GM may add secrets to, so a
                # player's own `||` must not pair with the GM's markers.
                content = _as_saved(secrets, pn.content, pn.user_id)
                _add_page(
                    s.campaign_id,
                    _title_for(s, f"{author}'s Notes"),
                    content,
                    "group",
                    pn.user_id,
                    s.session_date,
                )

        # Whether or not it had content, the legacy session is now consumed.
        db.delete(s)

    return created
