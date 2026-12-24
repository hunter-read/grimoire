"""Listing or exporting a wiki costs a fixed number of queries, however many pages it has.

Each page used to be checked on its own: campaign membership once per page (and
once more for its edit flag), plus a share lookup for every ``members`` page, so
a player listing a 500-page wiki sent well over a thousand identical queries.
Access is now decided once per request and the pages are filtered in memory.

The handlers are called directly with a session of their own, and only that
session's connection is counted, so the app's background threads can't add noise.
"""
import uuid
from contextlib import contextmanager

from sqlalchemy import event

from backend.auth import CurrentUser
from backend.config import SessionLocal
from backend.models import CampaignMember, User, WikiPage, WikiPageShare
from backend.models.wiki_maps import WikiMapPin
from backend.routers.campaigns._wiki_helpers import (
    PageAccess,
    page_editable,
    page_shares,
    page_visible,
)
from backend.routers.campaigns.wiki import (
    get_page,
    list_pages,
    page_titles,
    reorder_pages,
    search_pages,
)
from backend.routers.campaigns._schemas import WikiReorder
from backend.routers.campaigns.wiki_io import export_wiki
from backend.tests.conftest import make_campaign


@contextmanager
def _counted(db):
    statements: list[str] = []
    conn = db.connection()

    def record(_conn, _cursor, statement, *_args):
        statements.append(statement)

    event.listen(conn, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(conn, "before_cursor_execute", record)


def _user(role: str) -> User:
    db = SessionLocal()
    try:
        user = User(username=f"wq-{role}-{uuid.uuid4().hex[:8]}", role=role)
        db.add(user)
        db.commit()
        db.refresh(user)
        return user
    finally:
        db.close()


def _viewer(user: User) -> CurrentUser:
    return CurrentUser(id=user.id, username=user.username, role=user.role)


def _setup():
    """A GM campaign with one accepted player."""
    gm = _user("gm")
    player = _user("player")
    campaign = make_campaign(gm.id, is_gm_campaign=True)
    db = SessionLocal()
    try:
        db.add(CampaignMember(campaign_id=campaign.id, user_id=player.id, status="accepted"))
        db.commit()
    finally:
        db.close()
    return gm, player, campaign


_VISIBILITIES = ("group", "members", "gm")


def _add_pages(campaign_id: str, author_id: str, shared_with: str, count: int) -> None:
    """``count`` pages cycling through every visibility; members pages shared with a player."""
    db = SessionLocal()
    try:
        for i in range(count):
            vis = _VISIBILITIES[i % len(_VISIBILITIES)]
            page = WikiPage(
                campaign_id=campaign_id,
                title=f"Page {uuid.uuid4().hex[:8]}",
                slug=f"page-{uuid.uuid4().hex}",
                body="Some text about the tavern.",
                visibility=vis,
                page_type="note",
                created_by_id=author_id,
            )
            db.add(page)
            db.flush()
            if vis == "members" and i % 2:
                db.add(WikiPageShare(page_id=page.id, user_id=shared_with, can_write=i % 4 == 1))
        db.commit()
    finally:
        db.close()


def _count(call) -> tuple[int, object]:
    db = SessionLocal()
    try:
        with _counted(db) as statements:
            result = call(db)
        return len(statements), result
    finally:
        db.close()


class TestListQueryCount:
    def test_member_listing_is_constant_in_page_count(self):
        gm, player, campaign = _setup()
        viewer = _viewer(player)

        def listing(db):
            return list_pages(
                campaign.id, mine=False, include_hidden=False, current_user=viewer, db=db
            )

        _add_pages(campaign.id, gm.id, player.id, 1)
        one, rows_one = _count(listing)
        _add_pages(campaign.id, gm.id, player.id, 199)
        many, rows_many = _count(listing)

        assert len(rows_many) > len(rows_one)
        assert one <= 7
        assert many == one

    def test_listing_flags_still_follow_visibility(self):
        gm, player, campaign = _setup()
        _add_pages(campaign.id, gm.id, player.id, 12)
        _, rows = _count(
            lambda db: list_pages(
                campaign.id,
                mine=False,
                include_hidden=False,
                current_user=_viewer(player),
                db=db,
            )
        )
        db = SessionLocal()
        try:
            pages = {p.id: p for p in db.query(WikiPage).filter_by(campaign_id=campaign.id)}
            shares = {
                s.page_id: bool(s.can_write)
                for s in db.query(WikiPageShare).filter_by(user_id=player.id)
            }
        finally:
            db.close()
        listed = {r["id"]: r for r in rows}
        expected = {
            pid
            for pid, p in pages.items()
            if p.visibility == "group" or (p.visibility == "members" and pid in shares)
        }
        assert set(listed) == expected
        for pid, row in listed.items():
            assert row["can_edit"] == (
                pages[pid].visibility == "group" or shares.get(pid, False)
            )

    def test_other_page_lists_are_constant_too(self):
        gm, player, campaign = _setup()
        viewer = _viewer(player)

        calls = {
            "titles": lambda db: page_titles(campaign.id, current_user=viewer, db=db),
            "search": lambda db: search_pages(campaign.id, q="tavern", current_user=viewer, db=db),
            "export": lambda db: export_wiki(campaign.id, format="json", current_user=viewer, db=db),
        }
        _add_pages(campaign.id, gm.id, player.id, 2)
        before = {name: _count(call)[0] for name, call in calls.items()}
        _add_pages(campaign.id, gm.id, player.id, 60)
        after = {name: _count(call)[0] for name, call in calls.items()}
        assert after == before

    def test_a_maps_pins_are_checked_together(self):
        gm, player, campaign = _setup()
        _add_pages(campaign.id, gm.id, player.id, 1)
        db = SessionLocal()
        try:
            page = db.query(WikiPage).filter_by(campaign_id=campaign.id, visibility="group").one()
            page.page_type = "map"
            db.commit()
            page_id = page.id
        finally:
            db.close()

        def pin(count):
            db = SessionLocal()
            try:
                for i in range(count):
                    db.add(
                        WikiMapPin(
                            page_id=page_id,
                            x=0.5,
                            y=0.5,
                            visibility="page" if i % 2 else "gm",
                            target_page_id=page_id if i % 2 else None,
                        )
                    )
                db.commit()
            finally:
                db.close()

        def reading(db):
            return get_page(campaign.id, page_id, current_user=_viewer(player), db=db)

        pin(2)
        few, _ = _count(reading)
        pin(40)
        many, seen = _count(reading)
        assert many == few
        assert len(seen["pins"]) == 21

    def test_reorder_checks_access_once(self):
        gm, player, campaign = _setup()
        _add_pages(campaign.id, player.id, gm.id, 3)
        db = SessionLocal()
        try:
            ids = [p.id for p in db.query(WikiPage).filter_by(campaign_id=campaign.id)]
        finally:
            db.close()

        def reorder(db):
            return reorder_pages(
                campaign.id, WikiReorder(ordered_ids=ids), current_user=_viewer(player), db=db
            )

        before, _ = _count(reorder)
        _add_pages(campaign.id, player.id, gm.id, 30)
        db = SessionLocal()
        try:
            ids = [p.id for p in db.query(WikiPage).filter_by(campaign_id=campaign.id)]
        finally:
            db.close()
        after, _ = _count(reorder)
        # Writes scale with the pages moved; the access checks no longer do.
        assert after - before <= 33

    def test_backlinks_are_checked_in_one_pass(self):
        gm, player, campaign = _setup()
        db = SessionLocal()
        try:
            target = WikiPage(
                campaign_id=campaign.id,
                title="Target",
                slug=f"target-{uuid.uuid4().hex[:6]}",
                body="",
                visibility="group",
                page_type="note",
                created_by_id=gm.id,
            )
            db.add(target)
            db.commit()
            target_id = target.id
        finally:
            db.close()

        from backend.models import WikiPageLink

        def link_from(n: int, visibility: str) -> None:
            db = SessionLocal()
            try:
                for _ in range(n):
                    src = WikiPage(
                        campaign_id=campaign.id,
                        title=f"Src {uuid.uuid4().hex[:6]}",
                        slug=f"src-{uuid.uuid4().hex}",
                        body="[[Target]]",
                        visibility=visibility,
                        page_type="note",
                        created_by_id=gm.id,
                    )
                    db.add(src)
                    db.flush()
                    db.add(
                        WikiPageLink(
                            campaign_id=campaign.id,
                            source_page_id=src.id,
                            target_page_id=target_id,
                        )
                    )
                db.commit()
            finally:
                db.close()

        def view(db):
            return get_page(campaign.id, target_id, current_user=_viewer(player), db=db)

        link_from(1, "group")
        link_from(1, "gm")
        before, page = _count(view)
        assert len(page["backlinks"]) == 1
        link_from(10, "group")
        link_from(10, "gm")
        after, page = _count(view)
        assert len(page["backlinks"]) == 11
        assert after == before


class TestPageVisibleHelpers:
    def _page(self, vis: str, author: str = "a", pid: str = "p1") -> WikiPage:
        return WikiPage(id=pid, visibility=vis, created_by_id=author)

    def test_author_sees_and_edits_every_visibility(self):
        for vis in _VISIBILITIES:
            assert page_visible(self._page(vis), "a", {})
            assert page_editable(self._page(vis), "a", {})

    def test_group_is_open_to_every_viewer(self):
        assert page_visible(self._page("group"), "b", {})
        assert page_editable(self._page("group"), "b", {})

    def test_members_page_needs_a_share_and_write_needs_can_write(self):
        page = self._page("members")
        assert not page_visible(page, "b", {})
        assert page_visible(page, "b", {"p1": False})
        assert not page_editable(page, "b", {"p1": False})
        assert page_editable(page, "b", {"p1": True})

    def test_gm_page_is_author_only(self):
        assert not page_visible(self._page("gm"), "b", {"p1": True})
        assert not page_editable(self._page("gm"), "b", {"p1": True})

    def test_removed_member_sees_nothing_even_their_own_page(self):
        gm, player, campaign = _setup()
        _add_pages(campaign.id, player.id, gm.id, 3)
        db = SessionLocal()
        try:
            db.query(CampaignMember).filter_by(
                campaign_id=campaign.id, user_id=player.id
            ).delete()
            db.commit()
            access = PageAccess(db, campaign, _viewer(player))
            pages = db.query(WikiPage).filter_by(campaign_id=campaign.id).all()
            assert not access.allowed
            assert access.shares == {}
            assert not any(access.can_view(p) or access.can_edit(p) for p in pages)
        finally:
            db.close()

    def test_page_shares_is_scoped_to_the_campaign(self):
        gm, player, campaign = _setup()
        other = make_campaign(gm.id, is_gm_campaign=True)
        _add_pages(campaign.id, gm.id, player.id, 6)
        _add_pages(other.id, gm.id, player.id, 6)
        db = SessionLocal()
        try:
            shares = page_shares(db, campaign.id, player.id)
            in_campaign = {
                p.id for p in db.query(WikiPage).filter_by(campaign_id=campaign.id)
            }
        finally:
            db.close()
        assert shares
        assert set(shares) <= in_campaign
