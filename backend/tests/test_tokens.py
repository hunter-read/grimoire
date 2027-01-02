"""Tests for token and token-folder endpoints."""
import hashlib

from PIL import Image as PILImage

from backend.config import SessionLocal
from backend.indexer import slugify
from backend.models import Token, User
from backend.tests.conftest import make_token


def _set_explicit_pref(username, allow):
    db = SessionLocal()
    u = db.query(User).filter_by(username=username).first()
    u.allow_explicit = allow
    db.commit()
    db.close()


class TestListTokensOrdering:
    """Paged by path so each page is a contiguous run of folders in the order
    the gallery displays them — see the matching maps tests."""

    def test_orders_by_path(self, client, admin_headers):
        # Filenames sort opposite to their folders, so the two orderings differ.
        make_token(filename="z.png", relative_path="DnD/Aaa/z.png")
        make_token(filename="a.png", relative_path="DnD/Zzz/a.png")
        resp = client.get("/api/tokens", headers=admin_headers)
        assert resp.status_code == 200
        paths = [
            t["relative_path"]
            for t in resp.json()["tokens"]
            if t["relative_path"].startswith("DnD/")
        ]
        assert paths == sorted(paths)
        assert paths[0].startswith("DnD/Aaa/")

    def test_orders_by_filename_when_asked(self, client, admin_headers):
        # The ungrouped gallery sorts by filename, so it pages that way too:
        # paging by path there made later pages insert cards throughout the
        # alphabet, among the ones already on screen.
        make_token(filename="z.png", relative_path="DnD/Aaa/z.png")
        make_token(filename="a.png", relative_path="DnD/Zzz/a.png")
        resp = client.get("/api/tokens?sort=name", headers=admin_headers)
        assert resp.status_code == 200
        rows = [t for t in resp.json()["tokens"] if t["relative_path"].startswith("DnD/")]
        names = [t["filename"] for t in rows]
        assert names == sorted(names)
        # Which is the opposite order to the paths.
        assert rows[0]["relative_path"].startswith("DnD/Zzz/")

    def test_rejects_an_unknown_sort(self, client, admin_headers):
        resp = client.get("/api/tokens?sort=bogus", headers=admin_headers)
        assert resp.status_code == 422


class TestListTokens:
    def test_returns_list(self, client, admin_headers):
        make_token()
        resp = client.get("/api/tokens", headers=admin_headers)
        assert resp.status_code == 200
        assert "total" in resp.json() and "tokens" in resp.json()

    def test_player_can_list(self, client, player_headers):
        make_token()
        resp = client.get("/api/tokens", headers=player_headers)
        assert resp.status_code == 200

    def test_unauthenticated_denied(self, client):
        client.cookies.clear()
        assert client.get("/api/tokens").status_code == 401

    def test_pagination(self, client, admin_headers):
        make_token()
        resp = client.get("/api/tokens?limit=1&offset=0", headers=admin_headers)
        assert resp.status_code == 200
        assert len(resp.json()["tokens"]) <= 1

    def test_explicit_hidden_when_disabled(self, client, player_headers):
        t = make_token(is_explicit=True)
        _set_explicit_pref("playeruser", False)
        try:
            ids = {
                row["id"]
                for row in client.get("/api/tokens", headers=player_headers).json()["tokens"]
            }
            assert t.id not in ids
        finally:
            _set_explicit_pref("playeruser", True)


class TestTokenFolders:
    def test_list_folders(self, client, admin_headers):
        resp = client.get("/api/token-folders", headers=admin_headers)
        assert resp.status_code == 200
        assert "folders" in resp.json()

    def test_gm_can_set_folder_tags(self, client, gm_headers):
        make_token(relative_path="tokens/Goblins/scout.png")
        resp = client.patch(
            "/api/token-folders",
            json={"path": "Goblins", "tags": ["enemy", "horde"]},
            headers=gm_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["tags"] == ["enemy", "horde"]
        # Second patch on the same path updates the existing row.
        resp = client.patch(
            "/api/token-folders",
            json={"path": "Goblins", "tags": ["enemy"]},
            headers=gm_headers,
        )
        assert resp.json()["tags"] == ["enemy"]

    def test_player_cannot_set_folder_tags(self, client, player_headers):
        resp = client.patch(
            "/api/token-folders",
            json={"path": "X", "tags": ["y"]},
            headers=player_headers,
        )
        assert resp.status_code == 403


class TestGetToken:
    def test_get_existing(self, client, admin_headers, tmp_path):
        # A real image so the PIL dimension read succeeds.
        f = tmp_path / "orc.png"
        PILImage.new("RGB", (64, 48)).save(str(f))
        t = make_token(filename="orc.png", filepath=str(f), relative_path="Sys/Folder/orc.png")
        resp = client.get(f"/api/tokens/{t.id}", headers=admin_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == t.id
        assert body["pixel_width"] == 64 and body["pixel_height"] == 48
        assert body["folder_path"] == "Folder"

    def test_get_handles_unreadable_image(self, client, admin_headers):
        # filepath doesn't exist → PIL open fails → dimensions None, still 200.
        t = make_token(filepath="/nonexistent/x.png")
        resp = client.get(f"/api/tokens/{t.id}", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.json()["pixel_width"] is None

    def test_nonexistent_returns_404(self, client, admin_headers):
        assert client.get("/api/tokens/nope", headers=admin_headers).status_code == 404

    def test_explicit_denied_when_disabled(self, client, player_headers):
        t = make_token(is_explicit=True)
        _set_explicit_pref("playeruser", False)
        try:
            assert (
                client.get(f"/api/tokens/{t.id}", headers=player_headers).status_code == 403
            )
        finally:
            _set_explicit_pref("playeruser", True)


class TestServeTokenFile:
    def test_serves_existing_file(self, client, admin_headers, tmp_path):
        f = tmp_path / "kobold.png"
        f.write_bytes(b"fake-png")
        t = make_token(filename="kobold.png", filepath=str(f))
        resp = client.get(f"/api/tokens/{t.id}/file", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/png"
        assert resp.content == b"fake-png"

    def test_svg_token_is_served_as_an_inert_document(self, client, admin_headers, tmp_path):
        f = tmp_path / "rune.svg"
        f.write_bytes(b'<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"/>')
        t = make_token(filename="rune.svg", filepath=str(f))
        resp = client.get(f"/api/tokens/{t.id}/file", headers=admin_headers)
        assert resp.status_code == 200
        csp = resp.headers["content-security-policy"]
        assert "sandbox" in csp
        assert "default-src 'none'" in csp

    def test_missing_token_returns_404(self, client, admin_headers):
        assert (
            client.get("/api/tokens/does-not-exist/file", headers=admin_headers).status_code
            == 404
        )

    def test_file_absent_marks_missing(self, client, admin_headers, tmp_path):
        t = make_token(filename="gone.png", filepath=str(tmp_path / "gone.png"))
        resp = client.get(f"/api/tokens/{t.id}/file", headers=admin_headers)
        assert resp.status_code == 404
        db = SessionLocal()
        try:
            assert db.query(Token).filter_by(id=t.id).first().is_missing
        finally:
            db.close()


class TestServeTokenThumbnail:
    def test_returns_thumbnail_when_present(self, client, admin_headers, tmp_path, monkeypatch):
        from backend.routers.tokens import core

        thumb_root = tmp_path / "thumbs"
        (thumb_root / "tokens").mkdir(parents=True)
        monkeypatch.setattr(core, "THUMB_DIR", str(thumb_root))

        t = make_token(filename="dragon-token.png", filepath=str(tmp_path / "dragon-token.png"))
        slug = slugify("dragon token")
        fhash = hashlib.md5(t.filepath.encode()).hexdigest()[:8]
        (thumb_root / "tokens" / f"{slug}_{fhash}.webp").write_bytes(b"webp")

        resp = client.get(f"/api/tokens/{t.id}/thumbnail", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/webp"

    def test_serves_a_thumbnail_written_under_an_older_filename(
        self, client, admin_headers, tmp_path, monkeypatch
    ):
        """A token renamed after indexing still has its thumbnail on disk.

        The name embeds the filename stem as it was when the scan wrote it, so
        after a rename the composed name points at a file that never existed.
        The path hash still identifies the real one, and the frames people
        rename in bulk are exactly the case that turned up blank.
        """
        from backend.routers.tokens import core

        thumb_root = tmp_path / "thumbs"
        (thumb_root / "tokens").mkdir(parents=True)
        monkeypatch.setattr(core, "THUMB_DIR", str(thumb_root))

        t = make_token(
            filename="area-51-frame-1.png", filepath=str(tmp_path / "area-51-frame-1.png")
        )
        # Written when the file was still called zone-51-frame-1.png.
        fhash = hashlib.md5(t.filepath.encode()).hexdigest()[:8]
        (thumb_root / "tokens" / f"zone-51-frame-1_{fhash}.webp").write_bytes(b"webp")

        resp = client.get(f"/api/tokens/{t.id}/thumbnail", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "image/webp"

    def test_thumbnail_is_cacheable_and_revalidates(
        self, client, admin_headers, tmp_path, monkeypatch
    ):
        """A dense token grid must not refetch every thumbnail on every visit."""
        from backend.routers.tokens import core

        thumb_root = tmp_path / "thumbs"
        (thumb_root / "tokens").mkdir(parents=True)
        monkeypatch.setattr(core, "THUMB_DIR", str(thumb_root))

        t = make_token(filename="etag-token.png", filepath=str(tmp_path / "etag-token.png"))
        fhash = hashlib.md5(t.filepath.encode()).hexdigest()[:8]
        (thumb_root / "tokens" / f"{slugify('etag token')}_{fhash}.webp").write_bytes(b"webp")

        first = client.get(f"/api/tokens/{t.id}/thumbnail", headers=admin_headers)
        assert first.status_code == 200
        cache_control = first.headers["cache-control"]
        # Private: thumbnails are access-controlled, so a shared proxy must never
        # serve one user's to another. Not "immutable": this URL is not
        # content-addressed, so the browser has to revalidate (cheaply, via the
        # ETag) or a replaced image would never appear.
        assert "private" in cache_control
        assert "immutable" not in cache_control
        etag = first.headers["etag"]

        again = client.get(
            f"/api/tokens/{t.id}/thumbnail",
            headers={**admin_headers, "If-None-Match": etag},
        )
        assert again.status_code == 304

        stale = client.get(
            f"/api/tokens/{t.id}/thumbnail",
            headers={**admin_headers, "If-None-Match": '"outdated"'},
        )
        assert stale.status_code == 200

    def test_a_vanished_thumbnail_clears_the_flag_for_the_next_scan(
        self, client, admin_headers, tmp_path, monkeypatch
    ):
        """A row claiming a thumbnail whose file has gone must not stay broken.

        The scanner decides what to render from ``has_thumbnail``, so a row left
        claiming one it no longer has is never revisited and the image stays
        broken through every rescan. Clearing it on the failed read is what lets
        the next scan pick it up.
        """
        from backend.routers.tokens import core

        thumb_root = tmp_path / "thumbs"
        (thumb_root / "tokens").mkdir(parents=True)
        monkeypatch.setattr(core, "THUMB_DIR", str(thumb_root))

        t = make_token(
            filename="gone.png", filepath=str(tmp_path / "gone.png"), has_thumbnail=True
        )
        resp = client.get(f"/api/tokens/{t.id}/thumbnail", headers=admin_headers)
        assert resp.status_code == 404

        db = SessionLocal()
        refreshed = db.query(Token).filter(Token.id == t.id).first()
        flag = refreshed.has_thumbnail
        db.close()
        assert flag is False, "the next scan must see this row as un-thumbnailed"

    def test_a_served_thumbnail_leaves_the_flag_alone(
        self, client, admin_headers, tmp_path, monkeypatch
    ):
        from backend.routers.tokens import core

        thumb_root = tmp_path / "thumbs"
        (thumb_root / "tokens").mkdir(parents=True)
        monkeypatch.setattr(core, "THUMB_DIR", str(thumb_root))

        t = make_token(
            filename="here.png", filepath=str(tmp_path / "here.png"), has_thumbnail=True
        )
        fhash = hashlib.md5(t.filepath.encode()).hexdigest()[:8]
        (thumb_root / "tokens" / f"here_{fhash}.webp").write_bytes(b"webp")

        assert (
            client.get(f"/api/tokens/{t.id}/thumbnail", headers=admin_headers).status_code == 200
        )
        db = SessionLocal()
        refreshed = db.query(Token).filter(Token.id == t.id).first()
        flag = refreshed.has_thumbnail
        db.close()
        assert flag is True

    def test_missing_thumbnail_returns_404(self, client, admin_headers, tmp_path, monkeypatch):
        from backend.routers.tokens import core

        monkeypatch.setattr(core, "THUMB_DIR", str(tmp_path / "empty"))
        t = make_token(filename="no-thumb.png")
        assert (
            client.get(f"/api/tokens/{t.id}/thumbnail", headers=admin_headers).status_code
            == 404
        )

    def test_unknown_token_returns_404(self, client, admin_headers):
        assert (
            client.get("/api/tokens/nope/thumbnail", headers=admin_headers).status_code == 404
        )


class TestUpdateToken:
    def test_gm_can_update(self, client, gm_headers):
        t = make_token()
        resp = client.patch(
            f"/api/tokens/{t.id}",
            json={"description": "A fierce orc", "tags": ["orc"]},
            headers=gm_headers,
        )
        assert resp.status_code == 200
        detail = client.get(f"/api/tokens/{t.id}", headers=gm_headers).json()
        assert detail["description"] == "A fierce orc"
        assert detail["tags"] == ["orc"]

    def test_player_cannot_update(self, client, player_headers):
        t = make_token()
        resp = client.patch(
            f"/api/tokens/{t.id}", json={"description": "x"}, headers=player_headers
        )
        assert resp.status_code == 403

    def test_update_nonexistent_returns_404(self, client, gm_headers):
        resp = client.patch(
            "/api/tokens/nope", json={"description": "x"}, headers=gm_headers
        )
        assert resp.status_code == 404


class TestAnimatedTokens:
    """A .webm token is played, not drawn (issue #1083)."""

    def test_list_flags_a_video_token(self, client, admin_headers):
        make_token(filename="flame.webm", relative_path="Anim/flame.webm")
        make_token(filename="still.png", relative_path="Anim/still.png")
        resp = client.get("/api/tokens", headers=admin_headers)
        rows = {t["filename"]: t for t in resp.json()["tokens"] if t["relative_path"].startswith("Anim/")}
        assert rows["flame.webm"]["is_video"] is True
        assert rows["still.png"]["is_video"] is False

    def test_detail_flags_a_video_token_without_measuring_it(self, client, admin_headers, tmp_path):
        f = tmp_path / "flame.webm"
        f.write_bytes(b"\x1a\x45\xdf\xa3fake-webm")
        t = make_token(filename="flame.webm", filepath=str(f), relative_path="Anim/flame.webm")
        body = client.get(f"/api/tokens/{t.id}", headers=admin_headers).json()
        assert body["is_video"] is True
        assert body["is_archive"] is False
        assert body["pixel_width"] is None and body["pixel_height"] is None

    def test_an_archive_is_never_a_video(self, client, admin_headers):
        t = make_token(filename="pack.webm.zip", relative_path="Anim/pack.webm.zip")
        body = client.get(f"/api/tokens/{t.id}", headers=admin_headers).json()
        assert body["is_archive"] is True
        assert body["is_video"] is False

    def test_an_mp4_token_is_a_video_served_as_mp4(self, client, admin_headers, tmp_path):
        f = tmp_path / "ring.mp4"
        f.write_bytes(b"\x00\x00\x00\x18ftypmp42")
        t = make_token(filename="ring.mp4", filepath=str(f), relative_path="Anim/ring.mp4")
        assert client.get(f"/api/tokens/{t.id}", headers=admin_headers).json()["is_video"] is True
        resp = client.get(f"/api/tokens/{t.id}/file", headers=admin_headers)
        assert resp.headers["content-type"] == "video/mp4"

    def test_video_token_is_served_as_video(self, client, admin_headers, tmp_path):
        f = tmp_path / "flame.webm"
        f.write_bytes(b"\x1a\x45\xdf\xa3fake-webm")
        t = make_token(filename="flame.webm", filepath=str(f))
        resp = client.get(f"/api/tokens/{t.id}/file", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "video/webm"
        # Played in place, so no download hint, unlike a still token.
        assert "attachment" not in resp.headers.get("content-disposition", "")

    def test_a_still_token_is_still_a_download(self, client, admin_headers, tmp_path):
        f = tmp_path / "orc.png"
        f.write_bytes(b"fake-png")
        t = make_token(filename="orc.png", filepath=str(f))
        resp = client.get(f"/api/tokens/{t.id}/file", headers=admin_headers)
        assert "attachment" in resp.headers["content-disposition"]
