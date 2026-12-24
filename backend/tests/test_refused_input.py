"""Input that used to be stored, or worked through, before anything looked at it."""
import io
import time
import uuid
import zipfile

import pytest

from backend import config
from backend.addons import importer, transforms
from backend.addons import jsonpath as jp
from backend.addons.constants import MAX_QUERY_LENGTH
from backend.addons.manifest import AddonManifest
from backend.config import SessionLocal
from backend.models import Character, User, WikiPage
from backend.services.characters import compendium_credits

from .conftest import make_audio, make_book, make_campaign, make_game_system, make_map, make_model3d, make_token
from .test_character_importers import MANIFEST


def _uid(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


class TestTagFilters:
    @pytest.mark.parametrize("tags", ['["\\ud800"]', "[" * 10_000], ids=["surrogate", "nested"])
    @pytest.mark.parametrize("kind", ["maps", "tokens", "audio", "models"])
    def test_unreadable_tags_are_a_400(self, client, admin_headers, kind, tags):
        for path in (f"/api/{kind}", f"/api/{kind}/groups"):
            resp = client.get(path, params={"tags": tags}, headers=admin_headers)
            assert resp.status_code == 400, (path, resp.status_code)


class TestCharacterImport:
    def _payload(self, **changes):
        sheet = _uid("import-check")
        return {
            "schema_id": sheet,
            "schema": {"id": sheet, "name": "Check", "fields": {"hero": {"type": "text"}}},
            "name": "Someone",
            "data": {"hero": "Ash"},
            **changes,
        }

    def _import(self, client, headers, payload):
        return client.post("/api/characters/import", json={"payload": payload}, headers=headers)

    def _count(self):
        db = SessionLocal()
        try:
            return db.query(Character).count()
        finally:
            db.close()

    @pytest.mark.parametrize("data", [True, [1], "abc", 5])
    def test_data_that_is_not_an_object_is_refused(self, client, player_headers, data):
        before = self._count()
        assert self._import(client, player_headers, self._payload(data=data)).status_code == 400
        assert self._count() == before

    def test_a_schema_by_another_name_is_refused(self, client, player_headers):
        before = self._count()
        payload = self._payload(schema_id=_uid("elsewhere"))
        assert self._import(client, player_headers, payload).status_code == 400
        assert self._count() == before

    @pytest.mark.parametrize("data", [{"hero": "Ash"}, None])
    def test_a_file_that_agrees_with_itself_imports(self, client, player_headers, data):
        resp = self._import(client, player_headers, self._payload(data=data))
        assert resp.status_code == 200, resp.text


class TestRulesetEntries:
    def _ids(self, forked_from, entry_id="spell"):
        return compendium_credits._candidate_ids(entry_id, forked_from)

    def test_few_ids_are_tried_for_one_entry(self):
        for tricky in (":" * 150 + "-1" * 75, "a:-1" * 75):
            assert len(self._ids(tricky, "x" + "-1" * 99)) < 50

    def test_real_ids_are_all_tried(self):
        assert self._ids("Core: Book:fireball-2", "fireball-2-2") >= {
            "fireball-2-2", "fireball-2", "fireball"
        }

    @pytest.mark.parametrize("field,value", [
        ("forked_from", ":" * 2000 + "-1" * 2000), ("entry_id", "x" * 201)
    ])
    def test_an_over_long_id_is_refused(self, client, gm_headers, field, value):
        body = {"content_type": "spell", "data": {"name": "A"}, field: value}
        resp = client.post("/api/rulesets/any/entries", json=body, headers=gm_headers)
        assert resp.status_code == 422


class TestImporterWork:
    def _manifest(self, path):
        return AddonManifest.model_validate(
            {**MANIFEST, "importer": {**MANIFEST["importer"], "fields": {"skills": path}}}
        )

    def test_a_large_membership_filter_is_quick(self):
        n = 50_000
        document = {
            "who": {"name": "A"},
            "all": [{"id": f"id-{i}"} for i in range(n)],
            "chosen": [f"no-{i}" for i in range(n)],
        }
        manifest = self._manifest("$.all[?(@.id in $.chosen[*])].id")
        began = time.monotonic()
        try:
            importer.map_document(manifest, document)
        except importer.ImporterError:
            pass
        assert time.monotonic() - began < 10

    @pytest.mark.parametrize("path", [
        "$.all[?(@.level <= $.big)].id",
        "$.all[?(@.level == $.big)].id",
        "$.all[?(@.big != $.big)].id",
        "$.all[?(@.big in $.big)].id",
    ])
    def test_comparing_with_a_large_list_is_quick(self, path):
        """A value beside a list is one step: the list is not measured for each item."""
        n = 20_000
        document = {
            "who": {"name": "A"},
            "big": [0] * n,
            "all": [{"id": str(i), "level": 1, "big": [0] * 5} for i in range(n)],
        }
        began = time.monotonic()
        try:
            importer.map_document(self._manifest(path), document)
        except importer.ImporterError:
            pass
        assert time.monotonic() - began < 10

    def test_membership_still_finds_every_kind_of_value(self):
        document = {
            "all": [{"id": 1}, {"id": "1"}, {"id": True}, {"id": [1, 2]}, {"id": 3}],
            "chosen": ["1", [1, 2], 3.0],  # a list counts as what it holds
        }
        found = jp.values(document, "$.all[?(@.id in $.chosen[*])].id")
        assert found == [1, "1", 3]

    def test_too_much_work_is_an_importer_error(self, monkeypatch):
        monkeypatch.setattr(jp, "MAX_WORK", 50)
        document = {"who": {"name": "A"}, "all": [{"id": i} for i in range(100)]}
        with pytest.raises(importer.ImporterError):
            importer.map_document(self._manifest("$.all[*].id"), document)


class TestNumbers:
    @pytest.mark.parametrize("value", ["inf", "-inf", "nan", "1e999"])
    def test_a_number_with_no_end_is_left_as_text(self, value):
        assert transforms.modifier(value) == value
        assert transforms.signed(value) == value

    def test_ordinary_numbers_still_convert(self):
        assert transforms.modifier("16") == "3"


class TestMetadataQuery:
    @pytest.mark.parametrize("field", ["query", "identity"])
    def test_an_over_long_one_is_refused(self, client, gm_headers, field):
        system = make_game_system()
        book = make_book(system.id)
        for path in (f"/api/systems/{system.id}", f"/api/books/{book.id}"):
            route = "metadata-search" if field == "query" else "metadata-fetch"
            body = {"source_id": "x", field: "a" * 10_240}
            resp = client.post(f"{path}/{route}", json=body, headers=gm_headers)
            assert resp.status_code == 422, path

    def test_an_ordinary_length_reaches_the_source(self, client, gm_headers):
        resp = client.post(
            f"/api/systems/{make_game_system().id}/metadata-search",
            json={"source_id": "no-such-source", "query": "a" * MAX_QUERY_LENGTH},
            headers=gm_headers,
        )
        assert resp.status_code == 400 and "no-such-source" in resp.text


class TestWikiTitles:
    @pytest.fixture
    def campaign(self, gm_id):
        return make_campaign(gm_id, is_gm_campaign=True).id

    def _create(self, client, headers, campaign, **page):
        return client.post(f"/api/campaigns/{campaign}/wiki", json=page, headers=headers)

    def _stored_long(self, campaign, owner, length=4000):
        """A page from before titles had a limit."""
        db = SessionLocal()
        try:
            page = WikiPage(campaign_id=campaign, title="T" * length, slug="t" * length, body="Text.", created_by_id=owner)
            db.add(page)
            db.commit()
            return page.id
        finally:
            db.close()

    def test_a_title_has_a_longest_length(self, client, gm_headers, campaign):
        assert self._create(client, gm_headers, campaign, title="t" * 256).status_code == 422
        kept = self._create(client, gm_headers, campaign, title="t" * 255)
        assert kept.status_code == 201, kept.text
        page = f"/api/campaigns/{campaign}/wiki/{kept.json()['id']}"
        assert client.patch(page, json={"title": "u" * 256}, headers=gm_headers).status_code == 422

    def test_two_pages_with_the_longest_title_get_slugs_that_fit(self, client, gm_headers, campaign):
        slugs = [
            self._create(client, gm_headers, campaign, title="t" * 255).json()["slug"]
            for _ in range(2)
        ]
        assert len(set(slugs)) == 2 and max(map(len, slugs)) <= 255

    @pytest.mark.sqlite_only  # PostgreSQL never stored a slug this long.
    def test_a_page_with_an_older_long_title_can_still_be_edited_and_exported(
        self, client, gm_headers, gm_id, campaign
    ):
        page_id = self._stored_long(campaign, gm_id)
        page = f"/api/campaigns/{campaign}/wiki/{page_id}"
        body = {"title": "T" * 4000, "body": "Changed."}
        assert client.patch(page, json=body, headers=gm_headers).status_code == 200
        resp = client.get(f"/api/campaigns/{campaign}/wiki/export?format=md", headers=gm_headers)
        assert resp.status_code == 200
        names = zipfile.ZipFile(io.BytesIO(resp.content)).namelist()
        assert names and max(len(n.encode()) for n in names) <= 255

    def test_a_link_too_long_to_be_a_title_makes_no_page(self, client, gm_headers, campaign):
        made = self._create(client, gm_headers, campaign, title="Hub", body=f"[[{'x' * 300}]]")
        assert made.status_code == 201, made.text
        db = SessionLocal()
        try:
            assert db.query(WikiPage).filter_by(campaign_id=campaign).count() == 1
        finally:
            db.close()

    def test_an_imported_title_is_cut_to_fit(self, client, gm_headers, campaign):
        text = f"---\ntitle: {'I' * 400}\n---\nBody."
        resp = client.post(
            f"/api/campaigns/{campaign}/wiki/import",
            files={"file": ("page.md", text.encode(), "text/markdown")},
            headers=gm_headers,
        )
        assert resp.status_code in (200, 201), resp.text
        db = SessionLocal()
        try:
            titles = [t for (t,) in db.query(WikiPage.title).filter_by(campaign_id=campaign)]
            assert titles == ["I" * 255]
        finally:
            db.close()


class TestFileNames:
    @pytest.fixture
    def folder(self):
        import os

        name = _uid("Names")
        path = os.path.join(config.LIBRARY_PATH, "maps", name)
        os.makedirs(path)
        with open(os.path.join(path, "a.png"), "wb") as f:
            f.write(b"x")
        yield f"maps/{name}"
        import shutil

        shutil.rmtree(path, ignore_errors=True)

    @pytest.mark.parametrize("root", [".", "./", "maps/.."])
    def test_the_root_is_no_place_for_a_file(self, client, admin_headers, folder, root):
        moved = client.post(
            "/api/files/move",
            json={"sources": [f"{folder}/a.png"], "destination": root},
            headers=admin_headers,
        )
        assert moved.status_code == 400, moved.text
        made = client.post(
            "/api/files/folder", json={"parent": root, "name": "new"}, headers=admin_headers
        )
        assert made.status_code == 400, made.text

    @pytest.mark.parametrize(
        "name",
        [".grimoire-deleting-x", "a\r\nb", "a\u0085b", "a\u2028b", "\u202egnp.exe", "a\u200bb"],
    )
    def test_a_name_that_would_mislead_is_refused(self, client, admin_headers, folder, name):
        renamed = client.post(
            "/api/files/rename",
            json={"path": f"{folder}/a.png", "new_name": name},
            headers=admin_headers,
        )
        assert renamed.status_code == 400, renamed.text
        made = client.post(
            "/api/files/folder", json={"parent": folder, "name": name}, headers=admin_headers
        )
        assert made.status_code == 400, made.text

    def _rename(self, client, headers, path, name):
        return client.post(
            "/api/files/rename", json={"path": path, "new_name": name}, headers=headers
        )

    @pytest.mark.parametrize("had", ["old\u200e name", "Player\u0092s Map"])
    def test_a_name_may_keep_what_it_already_has(self, client, admin_headers, folder, had):
        """As an upload may have brought it: nobody can see it to take it out."""
        import os

        root = config.LIBRARY_PATH
        os.rename(os.path.join(root, folder, "a.png"), os.path.join(root, folder, f"{had}.png"))
        kept = self._rename(client, admin_headers, f"{folder}/{had}.png", f"{had} 2.png")
        assert kept.status_code == 200, kept.text
        more = self._rename(client, admin_headers, f"{folder}/{had} 2.png", f"{had}\u200b.png")
        assert more.status_code == 400, more.text

    @pytest.mark.parametrize("name,ok", [
        ("Player\u0092s Map.png", True), ("old\u200e name.png", True), ("a\nb.png", False),
        ("a\u0085b.png", False), (".grimoire-deleting-x.png", False),
    ])
    def test_an_upload_keeps_a_garbled_name_but_not_a_broken_one(self, folder, name, ok):
        from backend.services import library_fs as fs
        from backend.services.library_fs.uploads import validate_upload_name

        destination = fs.safe_join(folder)
        if ok:
            assert validate_upload_name(name, destination) == name
        else:
            with pytest.raises(fs.LibraryFSError):
                validate_upload_name(name, destination)

    def test_joiners_a_script_or_emoji_needs_are_kept(self, client, admin_headers, folder):
        name = "\u0639\u0644\u06cc\u200c\u0631\u0636\u0627 \u2764\ufe0f.png"
        renamed = client.post(
            "/api/files/rename",
            json={"path": f"{folder}/a.png", "new_name": name},
            headers=admin_headers,
        )
        assert renamed.status_code == 200, renamed.text


class TestExplicitResources:
    """Somebody with explicit content turned off is neither offered it nor may link it."""

    @pytest.fixture
    def quiet_gm(self, client, gm_id):
        db = SessionLocal()
        try:
            db.query(User).filter_by(id=gm_id).update({"allow_explicit": False})
            db.commit()
            yield
        finally:
            db.query(User).filter_by(id=gm_id).update({"allow_explicit": True})
            db.commit()
            db.close()

    MAKERS = {"map": make_map, "token": make_token, "audio": make_audio, "model": make_model3d}

    def _explicit(self, kind, **fields):
        """Marked so itself, or read from the folder of a system that is."""
        if kind in ("token", "model"):
            return self.MAKERS[kind](is_explicit=True, **fields)
        shelf = make_game_system(is_explicit=True)
        return self.MAKERS[kind](source_system_id=shelf.id, **fields)

    def _link(self, client, headers, campaign, kind, item):
        return client.post(
            f"/api/campaigns/{campaign}/resources",
            json={"resource_type": kind, "resource_id": item.id},
            headers=headers,
        ).status_code

    @pytest.mark.parametrize("kind", list(MAKERS))
    def test_media(self, client, gm_headers, gm_id, quiet_gm, kind):
        campaign = make_campaign(gm_id, is_gm_campaign=True).id
        name = _uid("spicy")
        item = self._explicit(kind, filename=f"{name}.bin")
        plain = self.MAKERS[kind](filename=f"{_uid('plain')}.bin")
        listed = client.get(
            "/api/campaigns/resources/search",
            params={"resource_type": kind, "q": name},
            headers=gm_headers,
        )
        assert item.id not in [r["resource_id"] for r in listed.json()]
        assert self._link(client, gm_headers, campaign, kind, item) == 404
        assert self._link(client, gm_headers, campaign, kind, plain) in (200, 201)

    def test_with_explicit_on_it_links(self, client, gm_headers, gm_id):
        campaign = make_campaign(gm_id, is_gm_campaign=True).id
        item = self._explicit("token")
        assert self._link(client, gm_headers, campaign, "token", item) in (200, 201)

    def test_books(self, client, gm_headers, gm_id, quiet_gm):
        campaign = make_campaign(gm_id, is_gm_campaign=True).id
        system = make_game_system()
        book = make_book(system.id, title=_uid("Spicy"), is_explicit=True)
        for url, params in (
            ("/api/campaigns/resources/search", {"resource_type": "book", "q": book.title}),
            (f"/api/campaigns/resources/suggested/{system.id}", {}),
        ):
            rows = client.get(url, params=params, headers=gm_headers).json()
            assert book.id not in [r["resource_id"] for r in rows]
        assert self._link(client, gm_headers, campaign, "book", book) == 404
        plain = make_book(system.id, title=_uid("Plain"))
        assert self._link(client, gm_headers, campaign, "book", plain) in (200, 201)
