"""Favorited tags count only the tags asked for, and count them the same way.

``/api/favorites`` enriches each favorited tag with how many items it covers.
That used to count every tag in the library and keep the few favorited ones,
which on a large library cost most of a second on every tab focus. The counts
are now taken for the favorited tags alone; these pin that they still agree
with the tags page, for tags on items, on folders and on both, and still cover
only what the viewer can see.
"""
import uuid

from sqlalchemy import event

from backend.config import SessionLocal
from backend.models import Tag, TokenFolder, User
from backend.services import tag_service
from backend.tests.conftest import make_book, make_game_system, make_map, make_token


def _label(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}"


def _tag_folder(model, folder: str, tags: list) -> None:
    db = SessionLocal()
    try:
        db.add(model(path=folder, tags=tags))
        db.commit()
    finally:
        db.close()


def _favorite_count(client, headers, internal):
    """The count ``/api/favorites`` reports for a favorited tag; None if it is left out."""
    resp = client.post(
        "/api/favorites", json={"item_type": "tag", "item_id": internal}, headers=headers
    )
    assert resp.status_code == 201, resp.text
    items = client.get("/api/favorites", headers=headers).json()["items"]
    match = [i for i in items if i["item_type"] == "tag" and i["item_id"] == internal]
    return match[0]["count"] if match else None


def _tags_page_count(client, headers, internal):
    """The count the tags page reports for a tag; None if it is not listed."""
    rows = client.get("/api/tags", headers=headers).json()["tags"]
    match = [t for t in rows if t["internal"] == internal]
    return match[0]["count"] if match else None


class TestFavoritedTagCounts:
    def test_a_tag_on_items(self, client, admin_headers):
        label = _label("Items")
        system = make_game_system()
        make_book(system.id, tags=[label])
        make_book(system.id, tags=[label])
        make_map(tags=[label])
        internal = label.lower()
        assert _favorite_count(client, admin_headers, internal) == 3
        assert _tags_page_count(client, admin_headers, internal) == 3

    def test_a_tag_on_a_folder(self, client, admin_headers):
        label = _label("Folder")
        folder = _label("Crypt")
        for name in ("a.png", "b.png"):
            make_token(filename=name, relative_path=f"tokens/{folder}/{name}")
        _tag_folder(TokenFolder, folder, [label])
        internal = label.lower()
        assert _favorite_count(client, admin_headers, internal) == 2
        assert _tags_page_count(client, admin_headers, internal) == 2

    def test_a_tag_on_items_and_a_folder(self, client, admin_headers):
        label = _label("Both")
        folder = _label("Vault")
        make_map(tags=[label])
        for name in ("a.png", "b.png"):
            make_token(filename=name, relative_path=f"tokens/{folder}/{name}")
        _tag_folder(TokenFolder, folder, [label])
        internal = label.lower()
        assert _favorite_count(client, admin_headers, internal) == 3
        assert _tags_page_count(client, admin_headers, internal) == 3

    def test_a_restricted_book_is_not_counted_for_a_player(
        self, client, admin_headers, player_headers
    ):
        label = _label("Restricted")
        system = make_game_system()
        make_book(system.id, tags=[label])
        make_book(system.id, tags=[label], access_level="gm")
        internal = label.lower()
        assert _favorite_count(client, admin_headers, internal) == 2
        assert _favorite_count(client, player_headers, internal) == 1
        assert _tags_page_count(client, player_headers, internal) == 1

    def test_a_tag_only_on_restricted_books_is_left_out_for_a_player(
        self, client, admin_headers, player_headers
    ):
        label = _label("Hidden")
        system = make_game_system()
        make_book(system.id, tags=[label], access_level="gm")
        internal = label.lower()
        # Its name answers for nothing the player can open, so it is not listed.
        assert _favorite_count(client, player_headers, internal) is None
        assert _tags_page_count(client, player_headers, internal) is None
        assert _favorite_count(client, admin_headers, internal) == 1

    def test_a_shelf_map_beside_a_restricted_book_is_not_counted_for_a_player(
        self, client, admin_headers, player_headers
    ):
        # A map read from a book shelf answers to that shelf's book (issue #1008).
        label = _label("Shelf")
        system = make_game_system(name=_label("Shelf System"))
        name = f"{_label('shelf')}.png"
        rel = f"books/{system.name}/Maps/{name}"
        path = f"/tmp/lib-{uuid.uuid4().hex[:8]}/{rel}"
        make_book(
            system_id=system.id,
            filename=name,
            filepath=path,
            relative_path=rel,
            category="map",
            access_level="gm",
        )
        make_map(
            filename=name,
            filepath=path,
            relative_path=rel,
            source_system_id=system.id,
            source_category="map",
            tags=[label],
        )
        make_map(tags=[label])
        internal = label.lower()
        assert _favorite_count(client, admin_headers, internal) == 2
        assert _favorite_count(client, player_headers, internal) == 1
        assert _tags_page_count(client, player_headers, internal) == 1

    def test_a_tag_only_in_a_hidden_system_is_left_out_for_a_player(
        self, client, player_headers
    ):
        label = _label("HiddenSystem")
        system = make_game_system(access_level="gm")
        make_book(system.id, tags=[label])
        internal = label.lower()
        assert _favorite_count(client, player_headers, internal) is None
        assert _tags_page_count(client, player_headers, internal) is None

    def test_variants_count_as_on_the_tags_page(self, client, player_headers):
        system = make_game_system()
        # Only on a visible variant: kept, counted as the shelf counts it - 0,
        # since a variant is shown behind its parent.
        seen = _label("SeenVariant")
        parent = make_book(system.id)
        make_book(system.id, tags=[seen], variant_parent_id=parent.id, variant_kind="print")
        # Only on a variant the player cannot see: left out.
        hidden = _label("HiddenVariant")
        other = make_book(system.id)
        make_book(
            system.id,
            tags=[hidden],
            variant_parent_id=other.id,
            variant_kind="print",
            access_level="gm",
        )
        for label in (seen, hidden):
            internal = label.lower()
            assert _favorite_count(client, player_headers, internal) == _tags_page_count(
                client, player_headers, internal
            )
        assert _favorite_count(client, player_headers, seen.lower()) == 0
        assert _favorite_count(client, player_headers, hidden.lower()) is None

    def test_a_tag_nothing_carries_is_left_out(self, client, admin_headers):
        assert _favorite_count(client, admin_headers, _label("nothing").lower()) is None


class TestFilteredCounts:
    """The narrowed counts are the full counts' answers for those tags."""

    def test_link_counts_for_some_tags_match_the_full_counts(self):
        label = _label("Some")
        other = _label("Other")
        system = make_game_system()
        make_book(system.id, tags=[label, other])
        make_map(tags=[label])
        db = SessionLocal()
        try:
            tag = db.query(Tag).filter(Tag.internal == label.lower()).one()
            full = tag_service.live_link_counts(db)
            narrowed = tag_service.live_link_counts(db, tag_ids={tag.id})
            assert narrowed == {tag.id: full[tag.id]} == {tag.id: 2}
            # Asking for no tags counts nothing, rather than everything.
            assert tag_service.live_link_counts(db, tag_ids=set()) == {}
        finally:
            db.close()

    def test_link_counts_for_some_tags_match_for_a_player(self, player_headers):
        # player_headers creates the player; only the user row is needed here.
        label = _label("Seen")
        system = make_game_system()
        make_book(system.id, tags=[label])
        make_book(system.id, tags=[label], access_level="gm")
        db = SessionLocal()
        try:
            player = db.query(User).filter(User.username == "playeruser").one()
            tag = db.query(Tag).filter(Tag.internal == label.lower()).one()
            full = tag_service.live_link_counts(db, user=player)
            narrowed = tag_service.live_link_counts(db, user=player, tag_ids={tag.id})
            # Access is checked only for the books the tag is on, with the same
            # answer: the gm-only book is still not counted.
            assert narrowed == {tag.id: full[tag.id]} == {tag.id: 1}
        finally:
            db.close()

    def test_keys_are_normalised_and_other_tags_are_left_out(self, player_headers):
        label = _label("Mixed")
        system = make_game_system()
        make_book(system.id, tags=[label])
        db = SessionLocal()
        try:
            player = db.query(User).filter(User.username == "playeruser").one()
            # Asked with the casing it was written in, still counts the links.
            assert tag_service.tag_totals(db, internals=[label])[label.lower()] == 1
            keep = tag_service.keep_for_viewer(db, player, [label.lower()])
            assert keep(label.lower(), 1) is True
            # A tag it was not asked about is never kept: nothing is known of it.
            assert keep(_label("unasked").lower(), 0) is False
        finally:
            db.close()

    def test_folder_counts_for_some_tags_match_the_full_counts(self):
        label = _label("Kept")
        other = _label("Skipped")
        folder = _label("Halls")
        make_token(filename="a.png", relative_path=f"tokens/{folder}/a.png")
        _tag_folder(TokenFolder, folder, [label, other])
        db = SessionLocal()
        try:
            full = tag_service.folder_tag_counts(db)
            narrowed = tag_service.folder_tag_counts(db, internals={label.lower()})
            assert set(narrowed) == {label.lower()}
            assert narrowed[label.lower()]["count"] == full[label.lower()]["count"] == 1
        finally:
            db.close()

    def test_a_tag_on_no_folder_runs_no_counting_query(self):
        tagged_folder = _label("Elsewhere")
        make_token(filename="a.png", relative_path=f"tokens/{tagged_folder}/a.png")
        _tag_folder(TokenFolder, tagged_folder, [_label("Folder")])
        statements: list[str] = []

        def record(conn, cursor, statement, *args):
            statements.append(statement)

        db = SessionLocal()
        bind = db.get_bind()
        event.listen(bind, "before_cursor_execute", record)
        try:
            assert tag_service.folder_tag_counts(db, internals={_label("absent").lower()}) == {}
        finally:
            event.remove(bind, "before_cursor_execute", record)
            db.close()
        # The tagged folders are read to see which tags they carry; nothing is
        # counted, since none of them carries the tag asked for.
        assert not [s for s in statements if "count(" in s.lower()]
