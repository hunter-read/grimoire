"""Tests for audio and audio folder endpoints."""
import errno
import io
import os
import struct
import tempfile
import threading
import time
import uuid
import wave
from concurrent.futures import ThreadPoolExecutor

import pytest
from PIL import Image

from backend import config
from backend.services.media import audio_artwork
from backend.tests.conftest import make_audio
from backend.config import SessionLocal
from backend.models import Audio, AudioFolder

M4B_FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "audio", "audiobook.m4b")


def _write_wav(path):
    with wave.open(path, "w") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(8000)
        w.writeframes(b"".join(struct.pack("<h", 0) for _ in range(800)))


@pytest.fixture(scope="module")
def audio_entry():
    return make_audio(tags=["ambient", "tavern"], artist="Bardcore", album="Taverns")


class TestListAudio:
    def test_returns_list(self, client, admin_headers, audio_entry):
        resp = client.get("/api/audio", headers=admin_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert "audio" in body
        assert "total" in body

    def test_contains_created_track(self, client, admin_headers, audio_entry):
        resp = client.get("/api/audio", headers=admin_headers)
        ids = [a["id"] for a in resp.json()["audio"]]
        assert audio_entry.id in ids

    def test_list_includes_audio_fields(self, client, admin_headers, audio_entry):
        resp = client.get("/api/audio", headers=admin_headers)
        assert resp.status_code == 200
        tracks = resp.json()["audio"]
        assert len(tracks) > 0
        for a in tracks:
            assert "duration" in a
            assert "title" in a
            assert "has_artwork" in a
            assert "is_missing" in a
            assert isinstance(a["is_missing"], bool)

    def test_player_can_list_audio(self, client, player_headers, audio_entry):
        resp = client.get("/api/audio", headers=player_headers)
        assert resp.status_code == 200

    def test_unauthenticated_denied(self, client):
        resp = client.get("/api/audio")
        assert resp.status_code == 401

    def test_pagination(self, client, admin_headers, audio_entry):
        resp = client.get("/api/audio?limit=1&offset=0", headers=admin_headers)
        assert resp.status_code == 200
        assert len(resp.json()["audio"]) <= 1


class TestGetAudio:
    def test_get_existing_track(self, client, admin_headers, audio_entry):
        resp = client.get(f"/api/audio/{audio_entry.id}", headers=admin_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert body["id"] == audio_entry.id
        assert body["duration"] == 123.5
        assert body["artist"] == "Bardcore"
        assert "folder_tags" in body

    def test_get_nonexistent_track(self, client, admin_headers):
        resp = client.get("/api/audio/does-not-exist", headers=admin_headers)
        assert resp.status_code == 404


class TestUpdateAudio:
    def test_gm_can_update_audio(self, client, gm_headers, audio_entry):
        resp = client.patch(
            f"/api/audio/{audio_entry.id}",
            json={"description": "A cozy tavern loop", "tags": ["ambient", "cozy"]},
            headers=gm_headers,
        )
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}

    def test_tags_keep_display_casing_on_update(self, client, gm_headers):
        # Shared tags preserve the entered casing; matching is case-insensitive.
        # Returned tags are sorted by display value (case-insensitive). Unique tag
        # names avoid reusing a display value set by another test.
        uid = uuid.uuid4().hex[:6]
        a = make_audio()
        resp = client.patch(
            f"/api/audio/{a.id}",
            json={"tags": [f"Alpha{uid}", f"BRAVO{uid}", f"charlie{uid}"]},
            headers=gm_headers,
        )
        assert resp.status_code == 200
        detail = client.get(f"/api/audio/{a.id}", headers=gm_headers).json()
        assert detail["tags"] == [f"Alpha{uid}", f"BRAVO{uid}", f"charlie{uid}"]

    def test_duplicate_tags_deduplicated_on_update(self, client, gm_headers):
        a = make_audio()
        resp = client.patch(
            f"/api/audio/{a.id}",
            json={"tags": ["ambient", "Ambient", "AMBIENT"]},
            headers=gm_headers,
        )
        assert resp.status_code == 200
        detail = client.get(f"/api/audio/{a.id}", headers=gm_headers).json()
        assert detail["tags"] == ["ambient"]

    def test_player_cannot_update_audio(self, client, player_headers, audio_entry):
        resp = client.patch(
            f"/api/audio/{audio_entry.id}",
            json={"description": "Player edit attempt"},
            headers=player_headers,
        )
        assert resp.status_code == 403


class TestAudioFolders:
    @pytest.fixture(scope="class")
    @classmethod
    def folder(cls):
        db = SessionLocal()
        try:
            f = AudioFolder(path="audio/Ambient", tags=["ambient"])
            db.add(f)
            db.commit()
            db.refresh(f)
            return {"id": f.id, "path": f.path}
        finally:
            db.close()

    def test_list_audio_folders(self, client, admin_headers, folder):
        resp = client.get("/api/audio-folders", headers=admin_headers)
        assert resp.status_code == 200
        body = resp.json()
        assert "folders" in body
        assert isinstance(body["folders"], list)

    def test_contains_created_folder(self, client, admin_headers, folder):
        resp = client.get("/api/audio-folders", headers=admin_headers)
        paths = [f["path"] for f in resp.json()["folders"]]
        assert "audio/Ambient" in paths

    def test_gm_can_update_folder_tags(self, client, gm_headers, folder):
        resp = client.patch(
            "/api/audio-folders",
            json={"path": "audio/Ambient", "tags": ["ambient", "soundscape"]},
            headers=gm_headers,
        )
        assert resp.status_code == 200

    def test_folder_tags_are_lowercased(self, client, gm_headers):
        make_audio(relative_path="audio/case-test/rain.mp3")
        resp = client.patch(
            "/api/audio-folders",
            json={"path": "case-test", "tags": ["Ambient", "TAVERN"]},
            headers=gm_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["tags"] == ["ambient", "tavern"]

    def test_player_cannot_update_folder_tags(self, client, player_headers):
        resp = client.patch(
            "/api/audio-folders",
            json={"path": "audio/test", "tags": ["test"]},
            headers=player_headers,
        )
        assert resp.status_code == 403


class TestServeAudioFile:
    @pytest.fixture(scope="class")
    @classmethod
    def real_track(cls):
        """An Audio row backed by a real .wav on disk, plus a folder cover image."""
        tmp = tempfile.mkdtemp()
        wav = os.path.join(tmp, "tone.wav")
        _write_wav(wav)
        Image.new("RGB", (16, 16), (10, 20, 30)).save(os.path.join(tmp, "cover.jpg"))
        a = make_audio(filename="tone.wav", filepath=wav, relative_path="audio/Ambient/tone.wav")
        return a

    def test_streams_existing_file(self, client, admin_headers, real_track):
        resp = client.get(f"/api/audio/{real_track.id}/file", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "audio/wav"
        assert len(resp.content) > 0

    def test_404_for_unknown_id(self, client, admin_headers):
        resp = client.get("/api/audio/does-not-exist/file", headers=admin_headers)
        assert resp.status_code == 404

    def test_missing_file_marks_record_and_404s(self, client, admin_headers):
        a = make_audio(
            filename="gone.mp3",
            filepath="/tmp/definitely-missing-xyz.mp3",
            relative_path="audio/gone.mp3",
        )
        resp = client.get(f"/api/audio/{a.id}/file", headers=admin_headers)
        assert resp.status_code == 404
        db = SessionLocal()
        try:
            assert db.query(Audio).filter_by(id=a.id).first().is_missing is True
        finally:
            db.close()

    def test_artwork_serves_folder_cover(self, client, admin_headers, real_track):
        resp = client.get(f"/api/audio/{real_track.id}/artwork", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("image/")
        assert len(resp.content) > 0

    def test_svg_folder_artwork_is_served_as_an_inert_document(self, client, admin_headers):
        tmp = tempfile.mkdtemp()
        wav = os.path.join(tmp, "tone.wav")
        _write_wav(wav)
        with open(os.path.join(tmp, "cover.svg"), "wb") as f:
            f.write(b'<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"/>')
        a = make_audio(filename="tone.wav", filepath=wav, relative_path="audio/Ambient/tone.wav")
        resp = client.get(f"/api/audio/{a.id}/artwork", headers=admin_headers)
        assert resp.status_code == 200
        assert "sandbox" in resp.headers["content-security-policy"]

    def test_artwork_404_when_none(self, client, admin_headers):
        # A row with no real file/folder cover and no embedded art.
        a = make_audio(filename="bare.mp3", filepath="/tmp/no-such-bare.mp3")
        resp = client.get(f"/api/audio/{a.id}/artwork", headers=admin_headers)
        assert resp.status_code == 404

    def test_artwork_404_for_unknown_id(self, client, admin_headers):
        resp = client.get("/api/audio/does-not-exist/artwork", headers=admin_headers)
        assert resp.status_code == 404

    def test_update_description_persists(self, client, gm_headers, real_track):
        resp = client.patch(
            f"/api/audio/{real_track.id}",
            json={"description": "A gentle tone"},
            headers=gm_headers,
        )
        assert resp.status_code == 200
        detail = client.get(f"/api/audio/{real_track.id}", headers=gm_headers).json()
        assert detail["description"] == "A gentle tone"

    def test_update_unknown_id_404s(self, client, gm_headers):
        resp = client.patch(
            "/api/audio/does-not-exist", json={"description": "x"}, headers=gm_headers
        )
        assert resp.status_code == 404


def _photo(path_or_file, seed=0, size=(1500, 1500), fmt="JPEG"):
    """A picture that does not compress to nothing, as a scanned cover does not."""
    noise = Image.effect_noise((size[0] // 4, size[1] // 4), 60 + seed).resize(size)
    Image.merge("RGB", (noise, noise, noise)).save(path_or_file, fmt, quality=95)


def _embed(wav, data, mime="image/jpeg"):
    from mutagen.id3 import APIC
    from mutagen.wave import WAVE

    f = WAVE(wav)
    if f.tags is None:
        f.add_tags()
    f.tags.delall("APIC")
    f.tags.add(APIC(encoding=3, mime=mime, type=3, desc="cover", data=data))
    f.save()


def _jpeg(seed=0):
    buf = io.BytesIO()
    _photo(buf, seed)
    return buf.getvalue()


class TestSmallArtwork:
    """`size=thumb`: a small copy of whichever cover the track shows."""

    @pytest.fixture
    def album(self, tmp_path, monkeypatch):
        """Builds a track in an album folder; the cache starts empty."""
        cache = tmp_path / "page_cache"
        cache.mkdir()
        monkeypatch.setattr(audio_artwork, "PAGE_CACHE_DIR", str(cache))
        audio_artwork._unreadable.clear()
        folder = tmp_path / "Album"
        folder.mkdir()

        def track(name="one.wav"):
            wav = folder / name
            _write_wav(str(wav))
            return make_audio(filename=name, filepath=str(wav), relative_path=f"audio/Album/{name}")

        track.folder = folder
        track.cached = lambda: sorted(p.name for p in cache.iterdir())
        return track

    def _get(self, client, headers, a, **extra):
        return client.get(f"/api/audio/{a.id}/artwork?size=thumb", headers={**headers, **extra})

    def _pixels(self, resp):
        assert resp.status_code == 200, resp.text
        assert resp.headers["content-type"] == "image/webp"
        with Image.open(io.BytesIO(resp.content)) as im:
            return im.size

    def test_folder_cover_is_small_and_shared_by_the_album(self, client, admin_headers, album):
        a, b = album("one.wav"), album("two.wav")
        _photo(album.folder / "cover.jpg")
        first = self._get(client, admin_headers, a)
        assert self._pixels(first) == (320, 320)
        assert len(first.content) < 50_000 < (album.folder / "cover.jpg").stat().st_size
        assert "private" in first.headers["cache-control"]
        second = self._get(client, admin_headers, b)
        assert second.content == first.content
        assert second.headers["etag"] == first.headers["etag"]
        assert len(album.cached()) == 1

    def test_unchanged_cover_is_not_sent_again(self, client, admin_headers, album):
        a = album()
        _photo(album.folder / "cover.jpg")
        etag = self._get(client, admin_headers, a).headers["etag"]
        again = self._get(client, admin_headers, a, **{"If-None-Match": etag})
        assert again.status_code == 304
        assert again.headers["etag"] == etag
        assert again.content == b""

    def test_embedded_art_is_shared_by_tracks_holding_the_same_picture(
        self, client, admin_headers, album
    ):
        a, b = album("one.wav"), album("two.wav")
        art = _jpeg()
        for t in (a, b):
            _embed(t.filepath, art)
        assert self._pixels(self._get(client, admin_headers, a)) == (320, 320)
        self._get(client, admin_headers, b)
        assert len(album.cached()) == 1

    def test_uploaded_then_folder_then_embedded(self, client, admin_headers, album):
        a = album()
        _embed(a.filepath, _jpeg(1))
        embedded = self._get(client, admin_headers, a).headers["etag"]
        _photo(album.folder / "cover.jpg", 2)
        folder = self._get(client, admin_headers, a).headers["etag"]
        upload = client.post(
            f"/api/audio/{a.id}/cover",
            files={"file": ("c.jpg", _jpeg(3), "image/jpeg")},
            headers=admin_headers,
        )
        assert upload.status_code == 200, upload.text
        uploaded = self._get(client, admin_headers, a).headers["etag"]
        assert len({embedded, folder, uploaded}) == 3
        client.delete(f"/api/audio/{a.id}/cover", headers=admin_headers)
        assert self._get(client, admin_headers, a).headers["etag"] == folder
        (album.folder / "cover.jpg").unlink()
        assert self._get(client, admin_headers, a).headers["etag"] == embedded

    def test_changed_cover_shows_at_once(self, client, admin_headers, album):
        a = album()
        cover = album.folder / "cover.jpg"
        _photo(cover, 1)
        old = self._get(client, admin_headers, a)
        _photo(cover, 2, size=(1200, 600))
        new = self._get(client, admin_headers, a, **{"If-None-Match": old.headers["etag"]})
        assert self._pixels(new) == (320, 160)

    def test_changed_embedded_art_shows_at_once(self, client, admin_headers, album):
        a = album()
        _embed(a.filepath, _jpeg(1))
        old = self._get(client, admin_headers, a).headers["etag"]
        _embed(a.filepath, _jpeg(9))
        assert self._get(client, admin_headers, a).headers["etag"] != old

    @pytest.mark.parametrize("where", ["folder", "embedded"])
    def test_an_unreadable_picture_is_no_cover(self, client, admin_headers, album, where):
        a = album()
        if where == "folder":
            (album.folder / "cover.jpg").write_bytes(b"not a picture")
        else:
            _embed(a.filepath, b"not a picture")
        assert self._get(client, admin_headers, a).status_code == 404
        assert album.cached() == []

    def test_an_unreadable_picture_is_tried_once_until_it_changes(
        self, client, admin_headers, album, monkeypatch
    ):
        tracks = [album(f"{i}.wav") for i in range(3)]
        cover = album.folder / "cover.jpg"
        cover.write_bytes(b"not a picture")
        tried = []
        real = audio_artwork.thumbnail_bytes
        monkeypatch.setattr(
            audio_artwork,
            "thumbnail_bytes",
            lambda *a, **how: tried.append(a) or real(*a, **how),
        )
        assert [self._get(client, admin_headers, t).status_code for t in tracks] == [404] * 3
        assert len(tried) == 1
        _photo(cover)
        assert self._get(client, admin_headers, tracks[0]).status_code == 200

    def test_a_passing_disk_error_is_not_remembered(
        self, client, admin_headers, album, monkeypatch
    ):
        a = album()
        _photo(album.folder / "cover.jpg")

        def fail(*args, **how):
            raise OSError(errno.EIO, "Input/output error")

        with monkeypatch.context() as m:
            m.setattr(audio_artwork, "thumbnail_bytes", fail)
            assert self._get(client, admin_headers, a).status_code == 404
        assert self._get(client, admin_headers, a).status_code == 200

    def test_a_failed_read_of_embedded_art_is_not_remembered(self, album, monkeypatch):
        a = album()
        art = (_jpeg(), "image/jpeg")
        answers = [art, None, art]
        monkeypatch.setattr(audio_artwork, "_extract_embedded_art", lambda _: answers.pop(0))
        small = audio_artwork.small_embedded(a.filepath, "thumb")
        assert small.render() is None
        assert small.render()

    def test_a_copy_swept_away_as_it_is_read_is_made_again(self, album, monkeypatch):
        cover = album.folder / "cover.jpg"
        _photo(cover)
        small = audio_artwork.small_cover(str(cover), "thumb")
        made = small.render()
        real = audio_artwork.get_or_render
        found = []

        def swept(*args, **how):
            found.append(real(*args, **how))
            if len(found) == 1:
                os.remove(found[0].path)
            return found[-1]

        monkeypatch.setattr(audio_artwork, "get_or_render", swept)
        assert small.render() == made
        assert len(found) == 2

    def test_a_photo_is_shown_the_right_way_up(self, client, admin_headers, album):
        a = album()
        exif = Image.Exif()
        exif[0x0112] = 6  # turned a quarter, as a phone saves a portrait
        Image.new("RGB", (800, 400), "red").save(album.folder / "cover.jpg", exif=exif)
        assert self._pixels(self._get(client, admin_headers, a)) == (160, 320)

    @pytest.mark.parametrize("mode", ["RGBA", "P"])
    def test_a_transparent_cover_stays_transparent(self, client, admin_headers, album, mode):
        a = album()
        clear = Image.new("RGBA", (400, 400), (255, 0, 0, 0))
        clear.convert(mode).save(album.folder / "cover.png", **({"transparency": 0} if mode == "P" else {}))
        resp = self._get(client, admin_headers, a)
        with Image.open(io.BytesIO(resp.content)) as im:
            assert im.convert("RGBA").getpixel((10, 10))[3] == 0

    def test_only_a_few_are_made_at_once(self, album, monkeypatch):
        """A page of tracks with a cover each does not decode them all together."""
        covers = [album.folder / f"{i}.jpg" for i in range(10)]
        for i, cover in enumerate(covers):
            _photo(cover, i, size=(40, 40))
        busy, most, lock = 0, 0, threading.Lock()
        real = audio_artwork.thumbnail_bytes

        def counted(source, size, **how):
            nonlocal busy, most
            with lock:
                busy += 1
                most = max(most, busy)
            time.sleep(0.02)
            with lock:
                busy -= 1
            return real(source, size, **how)

        monkeypatch.setattr(audio_artwork, "thumbnail_bytes", counted)
        with ThreadPoolExecutor(10) as pool:
            got = list(
                pool.map(lambda c: audio_artwork.small_cover(str(c), "thumb").render(), covers)
            )
        assert all(got)
        assert most <= 3

    def test_art_that_could_not_be_read_is_looked_for_again(self, album, monkeypatch):
        a = album()
        art = _jpeg()
        answers = [None, (art, "image/jpeg"), (art, "image/jpeg")]
        monkeypatch.setattr(audio_artwork, "_extract_embedded_art", lambda _: answers.pop(0))
        assert audio_artwork.small_embedded(a.filepath, "thumb") is None
        assert audio_artwork.small_embedded(a.filepath, "thumb").render()

    def test_a_picture_past_the_pixel_limit_is_no_cover(
        self, client, admin_headers, album, monkeypatch
    ):
        a = album()
        _photo(album.folder / "cover.jpg")
        monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
        assert self._get(client, admin_headers, a).status_code == 404

    @pytest.mark.parametrize("where", ["folder", "embedded"])
    def test_an_svg_is_served_as_it_is_and_inert(self, client, admin_headers, album, where):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" width="4" height="4"/>'
        a = album()
        if where == "folder":
            (album.folder / "cover.svg").write_bytes(svg)
        else:
            _embed(a.filepath, svg, "image/svg+xml")
        resp = self._get(client, admin_headers, a)
        assert resp.status_code == 200
        assert resp.content == svg
        assert "sandbox" in resp.headers["content-security-policy"]

    @pytest.mark.parametrize("size", ["", "?size=thumb"])
    def test_a_cover_is_typed_by_its_bytes_not_its_tag(self, client, admin_headers, album, size):
        a = album()
        url = f"/api/audio/{a.id}/artwork{size}"
        _embed(a.filepath, b"<html><script>1</script></html>", "text/html")
        assert client.get(url, headers=admin_headers).status_code == 404
        _embed(a.filepath, _jpeg(), "text/html")
        resp = client.get(url, headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("image/")
        if not size:
            buf = io.BytesIO()
            Image.new("RGB", (4, 4)).save(buf, "BMP")
            _embed(a.filepath, buf.getvalue(), "")
            assert client.get(url, headers=admin_headers).headers["content-type"] == "image/bmp"
            assert "sandbox" in resp.headers["content-security-policy"]

    def test_no_cover_and_unknown_size(self, client, admin_headers, album):
        a = album()
        assert self._get(client, admin_headers, a).status_code == 404
        gone = make_audio(filename="gone.wav", filepath=str(album.folder / "gone" / "x.wav"))
        assert self._get(client, admin_headers, gone).status_code == 404
        resp = client.get(f"/api/audio/{a.id}/artwork?size=640", headers=admin_headers)
        assert resp.status_code == 422

    def test_a_cover_gone_since_it_was_found_falls_back(self, album):
        assert audio_artwork.small_cover(str(album.folder / "nope.jpg"), "thumb") is None
        assert audio_artwork.small_embedded(str(album.folder / "nope.wav"), "thumb") is None

    def test_access_is_checked_even_for_a_copy_the_browser_holds(
        self, client, admin_headers, gm_headers, album
    ):
        """A guest sees the art of a track only once it is shared with them."""
        a = album()
        _photo(album.folder / "cover.jpg")
        etag = self._get(client, admin_headers, a).headers["etag"]
        assert self._get(client, {}, a).status_code == 401
        client.patch("/api/settings", json={"guest_access_enabled": True}, headers=admin_headers)
        campaign = client.post(
            "/api/campaigns", json={"name": "Artwork", "is_gm_campaign": True}, headers=gm_headers
        ).json()["id"]
        code = client.post(
            f"/api/campaigns/{campaign}/guests", json={"nickname": "Guest"}, headers=gm_headers
        ).json()["guest_code"]
        token = client.post("/api/auth/guest-login", json={"code": code}).json()["token"]
        client.cookies.clear()
        guest = {"Authorization": f"Bearer {token}"}
        assert self._get(client, guest, a).status_code == 403
        assert self._get(client, guest, a, **{"If-None-Match": etag}).status_code == 403
        shared = client.post(
            f"/api/campaigns/{campaign}/resources",
            json={"resource_type": "audio", "resource_id": a.id, "visibility": "public"},
            headers=gm_headers,
        )
        assert shared.status_code == 201, shared.text
        assert self._get(client, guest, a).status_code == 200

    def test_asked_for_at_once_it_is_made_once(self, album, monkeypatch):
        cover = album.folder / "cover.jpg"
        _photo(cover)
        made = []
        real = audio_artwork.thumbnail_bytes

        def slow(source, size, **how):
            made.append(source)
            time.sleep(0.05)
            return real(source, size, **how)

        monkeypatch.setattr(audio_artwork, "thumbnail_bytes", slow)
        # Past the limit on page renders, which these are not held to.
        monkeypatch.setattr(config, "RENDER_QUEUE_LIMIT", 1)
        with ThreadPoolExecutor(12) as pool:
            got = list(
                pool.map(
                    lambda _: audio_artwork.small_cover(str(cover), "thumb").render(),
                    range(12),
                )
            )
        assert len(made) == 1
        assert len(set(got)) == 1


@pytest.fixture(scope="module")
def book():
    return make_audio(
        filename="book.m4b", filepath=M4B_FIXTURE, relative_path="audio/Books/book.m4b"
    )


class TestAudiobook:
    """`.m4b` audiobooks play in the existing player and expose chapters (issue #564)."""

    def test_serves_m4b_as_mp4_audio(self, client, admin_headers, book):
        resp = client.get(f"/api/audio/{book.id}/file", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.headers["content-type"] == "audio/mp4"

    def test_range_request_for_seeking(self, client, admin_headers, book):
        headers = {**admin_headers, "Range": "bytes=100-199"}
        resp = client.get(f"/api/audio/{book.id}/file", headers=headers)
        assert resp.status_code == 206
        assert len(resp.content) == 100

    def test_chapters(self, client, player_headers, book):
        resp = client.get(f"/api/audio/{book.id}/chapters", headers=player_headers)
        assert resp.status_code == 200
        chapters = resp.json()["chapters"]
        assert [c["start"] for c in chapters] == [0.0, 0.4, 0.8]
        assert chapters[0]["title"] == "Prologue"

    def test_chapters_empty_for_track_without_markers(self, client, admin_headers):
        tmp = tempfile.mkdtemp()
        wav = os.path.join(tmp, "tone.wav")
        _write_wav(wav)
        a = make_audio(filename="tone.wav", filepath=wav)
        resp = client.get(f"/api/audio/{a.id}/chapters", headers=admin_headers)
        assert resp.json() == {"chapters": []}

    def test_chapters_empty_when_file_missing(self, client, admin_headers):
        a = make_audio(filename="gone.m4b", filepath="/tmp/definitely-missing-book.m4b")
        resp = client.get(f"/api/audio/{a.id}/chapters", headers=admin_headers)
        assert resp.status_code == 200
        assert resp.json() == {"chapters": []}

    def test_chapters_404_for_unknown_id(self, client, admin_headers):
        resp = client.get("/api/audio/does-not-exist/chapters", headers=admin_headers)
        assert resp.status_code == 404

    def test_chapters_require_auth(self, client, book):
        assert client.get(f"/api/audio/{book.id}/chapters").status_code == 401
