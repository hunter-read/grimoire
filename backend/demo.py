"""Demo-mode background task.

When ENABLE_DEMO_MODE is set, a background thread runs once per hour and, for
every non-admin (player/gm) account:

  * deletes all campaigns and leagues they own, and
  * clears everything else they may have created: characters, armies, pins,
    favorites, bookmarks, installed sheets and themes, API keys, share links,
    session notes and so on, including in campaigns owned by admins.

What an admin set up for a demo account is kept: its place in admin-owned
campaigns and leagues, and what was shared with it. Admin-owned campaigns and
admin personal data are never touched. This keeps a public demo instance from
accumulating content created by anonymous visitors.
"""

import threading
from typing import Optional

from sqlalchemy import bindparam, text
from sqlalchemy.orm import Session

from .config import SessionLocal, logger

_INTERVAL_SECONDS = 3600.0

# Per-user rows an admin gives a demo account, not ones a visitor makes. They
# stay, or the demo accounts would lose the showcase campaigns and leagues.
_ADMIN_GIVEN_TABLES = frozenset(
    {
        "campaign_members",
        "wiki_page_shares",
        "campaign_resource_shares",
        "league_members",
        "league_resource_shares",
        "user_access_grants",
    }
)

_thread: Optional[threading.Thread] = None
_stop_event = threading.Event()


def _clear_user_data(db: Session, user_id: str) -> None:
    """Delete what a demo account made for itself. Does not commit.

    The tables are the ones deleting an account clears, so a new kind of
    personal data is covered without a change here.
    """
    from .models import Army, Character, Ruleset
    from .services.armies import storage as roster_storage
    from .services.campaigns.user_data import _USER_DELETE_ONLY_TABLES, _USER_SCOPED_TABLES
    from .services.characters.images import remove_files_after_commit

    # Portraits and roster files go once the delete commits.
    remove_files_after_commit(
        db, [row[0] for row in db.query(Character.id).filter_by(user_id=user_id).all()]
    )
    roster_storage.delete_after_commit(
        db, [row[0] for row in db.query(Army.id).filter_by(user_id=user_id).all()]
    )
    params = {"uid": user_id}
    owned = "SELECT id FROM leagues WHERE organizer_id = :uid"
    books = f"SELECT id FROM league_resources WHERE league_id IN ({owned})"
    db.execute(text(f"DELETE FROM league_resource_shares WHERE resource_id IN ({books})"), params)
    for table in ("league_resources", "league_games", "league_members"):
        db.execute(text(f"DELETE FROM {table} WHERE league_id IN ({owned})"), params)
    db.execute(text("DELETE FROM leagues WHERE organizer_id = :uid"), params)

    for ruleset in db.query(Ruleset).filter_by(owner_id=user_id).all():
        db.delete(ruleset)
    db.flush()

    for table in (*_USER_SCOPED_TABLES, *_USER_DELETE_ONLY_TABLES):
        if table not in _ADMIN_GIVEN_TABLES:
            db.execute(text(f"DELETE FROM {table} WHERE user_id = :uid"), params)


def cleanup_demo_data() -> int:
    """Delete non-admin campaigns and reset non-admin personal data.

    Returns the number of campaigns removed.
    """
    from .models import Campaign, CampaignResource, User, WikiPage
    from .services.campaigns.upload_files import campaign_upload_paths, remove_after_commit
    from .services.campaigns.user_data import detach_campaign_characters, detach_child_campaigns

    db = SessionLocal()
    try:
        non_admin_ids = [
            row[0] for row in db.query(User.id).filter(User.role != "admin").all()
        ]
        if not non_admin_ids:
            return 0

        campaigns = db.query(Campaign).filter(Campaign.owner_id.in_(non_admin_ids)).all()
        count = len(campaigns)
        campaign_ids = [c.id for c in campaigns]

        if campaign_ids:
            # The campaign's mapped "all, delete-orphan" cascades remove most child
            # rows, but a few intra-subtree FKs would block the cascade because the
            # ORM can't order them: clear those up front so the cascade runs cleanly.
            #
            #   * wiki_page_links has no mapped relationship at all, so its rows
            #     referencing a deleted wiki page are never cleaned up — delete them.
            #   * wiki_pages.parent_id (self-ref) and wiki_pages.category_id /
            #     campaign_resources.category_id point sideways at sibling rows that
            #     are also being deleted; null them so order no longer matters.
            db.query(WikiPage).filter(WikiPage.campaign_id.in_(campaign_ids)).update(
                {WikiPage.parent_id: None, WikiPage.category_id: None},
                synchronize_session=False,
            )
            db.query(CampaignResource).filter(
                CampaignResource.campaign_id.in_(campaign_ids)
            ).update({CampaignResource.category_id: None}, synchronize_session=False)
            db.query(Campaign).filter(Campaign.id.in_(campaign_ids)).update(
                {Campaign.parent_campaign_id: None}, synchronize_session=False
            )
            # As when a user deletes a campaign themselves: its uploads go once
            # the delete commits, and characters and campaigns under it are kept.
            remove_after_commit(db, campaign_upload_paths(db, campaign_ids))
            detach_campaign_characters(db, campaign_ids)
            detach_child_campaigns(db, campaign_ids)
            db.execute(
                text("DELETE FROM wiki_page_links WHERE campaign_id IN :ids").bindparams(
                    bindparam("ids", expanding=True)
                ),
                {"ids": campaign_ids},
            )

        # Their other data, including what they added to campaigns they don't own.
        # Done before staging the campaign deletes so the cascade below doesn't
        # also try to remove rows these raw statements already cleared.
        for uid in non_admin_ids:
            _clear_user_data(db, uid)

        # Mapped "all, delete-orphan" cascades remove the campaigns' child rows.
        for campaign in campaigns:
            db.delete(campaign)

        db.commit()
        return count
    finally:
        db.close()


def _run() -> None:
    while not _stop_event.wait(_INTERVAL_SECONDS):
        logger.info("Demo-mode cleanup starting…")
        try:
            removed = cleanup_demo_data()
            logger.info(f"Demo-mode cleanup removed {removed} campaign(s).")
        except Exception as e:
            logger.error(f"Demo-mode cleanup error: {e}")


def start() -> None:
    """Start (or restart) the hourly demo cleanup thread."""
    global _thread
    stop()
    _stop_event.clear()
    _thread = threading.Thread(target=_run, daemon=True, name="grimoire-demo-cleanup")
    _thread.start()
    logger.info("Demo mode enabled: resetting non-admin data every hour.")


def stop() -> None:
    """Stop the demo cleanup thread if one is running."""
    global _thread
    _stop_event.set()
    if _thread and _thread.is_alive():
        _thread.join(timeout=5)
    _thread = None
    _stop_event.clear()
