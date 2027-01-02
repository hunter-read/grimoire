"""Files and text that are small to send and would be very large to work through.

Each is refused for what it says of itself, before the work: the samples would
take minutes or gigabytes, so a test that hangs here is the failure.
"""
import gzip
import io
import json
import tarfile
import time
import zipfile

import py7zr
import pytest
from PIL import Image

from backend import config, pdf_worker
from backend.config import SessionLocal
from backend.indexer import archive_budget, comics, thumbnails
from backend.models import Audio, GameSystem
from backend.render import documents
from backend.services.characters import rulesets
from backend.services.characters.catalog_query import CatalogRow
from backend.services.characters.compendium_links import LinkIndex, Reference
from backend.services.media import uvtt
from backend.services.page_export import render
from backend.tests.conftest import make_audio, make_game_system, make_map

MB = 1024 * 1024


def _png(width, height, mode="L"):
    """A flat picture: many pixels in few bytes."""
    out = io.BytesIO()
    Image.new(mode, (width, height)).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def quickly():
    started = time.monotonic()
    yield
    assert time.monotonic() - started < 10


class TestComics:
    @pytest.fixture
    def tar(self, tmp_path):
        def make(compression="", filler=0):
            path = tmp_path / f"comic-{compression or 'plain'}-{filler}.cbt"
            with tarfile.open(path, f"w:{compression}") as tf:
                members = [("0.bin", bytes(filler)), ("p2.png", b"two"), ("p1.png", b"one")]
                for name, data in members:
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    tf.addfile(info, io.BytesIO(data))
            return str(path)

        return make

    @pytest.mark.parametrize("compression", ["", "gz", "bz2", "xz"])
    def test_a_tar_is_paged_however_it_is_compressed(self, tar, compression):
        path = tar(compression, filler=3 * MB)
        assert comics.list_pages(path, ".cbt") == ["p1.png", "p2.png"]
        # In reading order, so the first page is behind the second in the file.
        assert comics.read_page(path, ".cbt", 1) == (b"one", "image/png")
        assert comics.read_page(path, ".cbt", 2) == (b"two", "image/png")

    @pytest.mark.parametrize("compression", ["gz", "bz2", "xz"])
    def test_one_that_unpacks_to_far_more_than_it_is(self, tar, compression, quickly):
        path = tar(compression, filler=80 * MB)
        assert comics.list_pages(path, ".cbt") == []
        assert comics.read_page(path, ".cbt", 1) is None

    def test_a_plain_tar_of_the_same_size_is_fine(self, tar):
        assert comics.page_count(tar(filler=80 * MB), ".cbt") == 2

    def test_one_that_takes_too_long(self, tar, monkeypatch):
        path = tar("gz")
        assert comics.page_count(path, ".cbt") == 2
        monkeypatch.setattr(archive_budget, "_MAX_SECONDS", -1)
        assert comics.page_count(path, ".cbt") == 0

    @pytest.mark.parametrize("mark", ["BZh9", "]\x00\x00", "\x1f"])
    def test_a_plain_tar_may_start_with_any_name(self, tmp_path, mark):
        path = tmp_path / "comic.cbt"
        with tarfile.open(path, "w") as tf:
            info = tarfile.TarInfo(f"{mark} Comic/p1.png".replace("\x00", "\x01"))
            info.size = 3
            tf.addfile(info, io.BytesIO(b"one"))
        assert comics.page_count(str(path), ".cbt") == 1

    def test_a_page_over_the_cap_is_not_read(self, tar):
        assert comics.read_page(tar(), ".cbt", 1, cap=2) is None

    @pytest.mark.parametrize("filler, page", [(MB, (b"one", "image/png")), (80 * MB, None)])
    def test_a_7z(self, tmp_path, filler, page, quickly):
        path = str(tmp_path / "comic.cb7")
        with py7zr.SevenZipFile(path, "w") as zf:
            zf.writestr(bytes(filler), "0.bin")
            zf.writestr(b"one", "p1.png")
        assert comics.read_page(path, ".cb7", 1) == page

    def test_a_large_archive_may_be_as_large_as_it_is(self, monkeypatch):
        monkeypatch.setattr(archive_budget.os.path, "getsize", lambda _path: 6 * 1024 * MB)
        assert archive_budget.unpacked_budget("big.cb7") == 12 * 1024 * MB


class TestEpub:
    def _epub(self, tmp_path, members):
        path = tmp_path / "book.epub"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("mimetype", "application/epub+zip")
            for name, data in members.items():
                zf.writestr(name, data)
        return str(path)

    @pytest.mark.parametrize("name", ["a.xhtml", "a.opf", "a.jpg"])
    def test_too_much_markup_is_refused_whatever_it_is_called(self, tmp_path, name, quickly):
        path = self._epub(tmp_path, {name: b"<p>word</p>" * (4 * MB)})
        with pytest.raises(documents.DocumentTooLarge, match="44 MB"):
            documents.open_document(path)
        for read in (
            lambda: pdf_worker.run(path, text_only=True),
            lambda: pdf_worker.ocr_page(path, 0, "eng"),
        ):
            with pytest.raises(documents.DocumentTooLarge):
                read()

    def test_a_gzipped_page_is_no_book(self, tmp_path, quickly):
        path = tmp_path / "book.epub"
        path.write_bytes(gzip.compress(b"<html><body>" + b"<p>word</p>" * MB + b"</body></html>"))
        with pytest.raises(documents.DocumentTooLarge, match="gzip"):
            documents.open_document(str(path))

    def test_pictures_are_not_counted(self, tmp_path, monkeypatch):
        monkeypatch.setattr(documents, "MAX_MARKUP_BYTES", 1000)
        noise = io.BytesIO()
        Image.effect_noise((200, 200), 90).save(noise, "PNG")
        documents.check_document(self._epub(tmp_path, {"a.png": noise.getvalue(), "a.xhtml": "x"}))

    def test_anything_else_is_left_to_the_reader(self, tmp_path):
        broken = tmp_path / "broken.epub"
        broken.write_bytes(b"PK\x03\x04 and then nothing")
        documents.check_document(str(broken))
        documents.check_document(str(tmp_path / "missing.epub"))


class TestPictures:
    def test_a_map_too_large_to_export(self, client, admin_headers, tmp_path, monkeypatch):
        path = tmp_path / "huge.png"
        path.write_bytes(_png(400, 300))
        m = make_map(filename="huge.png", filepath=str(path))
        url = f"/api/maps/{m.id}/export.uvtt"
        monkeypatch.setattr(thumbnails, "MAX_DECODE_PIXELS", 400 * 300 - 1)
        refused = client.get(url, headers=admin_headers)
        assert (refused.status_code, refused.json()["detail"]) == (
            400, "Map image is too large to export",
        )
        monkeypatch.setattr(thumbnails, "MAX_DECODE_PIXELS", 400 * 300)
        assert client.get(url, headers=admin_headers).status_code == 200

    def test_the_limit_is_a_hundred_megapixels(self, tmp_path, monkeypatch, quickly):
        assert thumbnails.MAX_DECODE_PIXELS == max(100_000_000, config.MAX_IMAGE_PIXELS)
        monkeypatch.setattr(thumbnails, "MAX_DECODE_PIXELS", 100_000_000)
        path = tmp_path / "huge.png"
        path.write_bytes(_png(10_001, 10_000, "1"))
        with pytest.raises(ValueError, match="too large"):
            uvtt.encode_map_image(str(path))
        assert not thumbnails.generate_thumbnail(str(path), str(tmp_path / "t.webp"))

    def test_a_jpeg_thumbnail_is_not_held_to_it(self, monkeypatch):
        monkeypatch.setattr(thumbnails, "MAX_DECODE_PIXELS", 99)
        out = io.BytesIO()
        Image.new("RGB", (100, 100)).save(out, "JPEG")
        assert thumbnails.thumbnail_bytes(io.BytesIO(out.getvalue()), (10, 10))
        # One in print colours is converted before it is shrunk, so it is.
        out = io.BytesIO()
        Image.new("CMYK", (100, 100)).save(out, "JPEG")
        with pytest.raises(Image.DecompressionBombError):
            thumbnails.thumbnail_bytes(io.BytesIO(out.getvalue()), (10, 10))

    @pytest.fixture(params=["audio", "systems"])
    def owner(self, request):
        """Something with a cover: its model, its id and the route."""
        made = make_audio() if request.param == "audio" else make_game_system()
        model = Audio if request.param == "audio" else GameSystem
        return model, made.id, f"/api/{request.param}/{made.id}/cover"

    def _cover(self, owner):
        db = SessionLocal()
        try:
            return db.get(owner[0], owner[1]).cover_image or ""
        finally:
            db.close()

    def test_a_cover_too_large_to_be_one(self, client, gm_headers, owner, tmp_path, quickly):
        huge = _png(8_000, 5_001, "1")
        sent = client.post(
            owner[2], files={"file": ("c.png", huge, "image/png")}, headers=gm_headers
        )
        assert (sent.status_code, sent.json()["detail"]) == (400, "Image is too large")

        path = tmp_path / "map.png"
        path.write_bytes(huge)
        source = make_map(filename="map.png", filepath=str(path))
        picked = client.post(
            f"{owner[2]}/from-source",
            json={"source_type": "map", "source_id": source.id},
            headers=gm_headers,
        )
        assert (picked.status_code, picked.json()["detail"]) == (400, "Image is too large")
        assert self._cover(owner) == ""

        path.write_bytes(_png(80, 50))
        picked = client.post(
            f"{owner[2]}/from-source",
            json={"source_type": "map", "source_id": source.id},
            headers=gm_headers,
        )
        assert picked.status_code == 200, picked.text
        assert self._cover(owner)


class TestEllipse:
    @pytest.mark.parametrize("size", [(1, 1), (2, 2), (3, 5), (101, 64), (300, 300), (9, 400)])
    def test_it_covers_what_a_finely_drawn_one_does(self, size):
        from PIL import ImageChops, ImageDraw

        w, h = size
        fine = Image.new("L", (w * 8, h * 8))
        ImageDraw.Draw(fine).ellipse((0, 0, w * 8 - 1, h * 8 - 1), fill=255)
        drawn = fine.resize(size, Image.Resampling.BOX)
        # Within a partly covered pixel or so of each other, at the edge alone.
        assert ImageChops.difference(render._ellipse_mask(w, h), drawn).getextrema()[1] <= 40

    def test_it_is_worked_out_at_the_size_it_is_used(self, monkeypatch, quickly):
        sizes = []
        new, frombytes = Image.new, Image.frombytes
        monkeypatch.setattr(Image, "new", lambda m, s, *a: sizes.append(s) or new(m, s, *a))
        monkeypatch.setattr(
            Image, "frombytes", lambda m, s, *a: sizes.append(s) or frombytes(m, s, *a)
        )
        out = render._mask_ellipse(new("RGB", (4960, 7016)))
        assert out.size == (4960, 7016)
        assert all(w * h <= 4960 * 7016 for w, h in sizes)


class TestEntries:
    def _row(self, name, **data):
        return CatalogRow(
            id=name, entry_id=name.lower(), source="pack", schema_id="s", content_type="class", name=name,
            origin="pack", data=data, ruleset=False,
        )

    def _followed(self, origin):
        rows = [self._row("Fury"), self._row("Berserker")]
        source = self._row("Rage", origin=origin)
        ref = Reference("origin", ("class",), qualified=True)
        return [row.name for row in LinkIndex(rows, ["pack"]).follow(source, [ref])]

    @pytest.mark.parametrize(
        "origin, names",
        [
            ("Fury", ["Fury"]),
            ("Fury (Berserker)", ["Fury", "Berserker"]),
            ("Fury   ( Berserker )", ["Fury", "Berserker"]),
            ("Nobody, Fury(Berserker)", ["Fury", "Berserker"]),
            ("(Berserker)", []),
            ("Fury ()", []),
            ("Fury (Berserker", []),
            ("Fury (A (Berserker))", []),
            ("Fury) (Berserker)", []),
            ("Fury " * 101, []),
        ],
    )
    def test_a_parent_and_its_part(self, origin, names):
        assert self._followed(origin) == names

    @pytest.mark.parametrize(
        "origin",
        ["a" + " " * 200_000 + "b", "a" + " " * 200_000 + "(b)", "(" * 200_000, "a," * 200_000],
        ids=["spaces", "spaces then a part", "brackets", "a long list"],
    )
    def test_long_text_is_no_name(self, origin):
        started = time.monotonic()
        assert self._followed(origin) == []
        assert time.monotonic() - started < 0.5

    def test_a_field_is_looked_up_under_so_many_names(self):
        tried = []

        class Counting(LinkIndex):
            def _match(self, source, ref, text):
                tried.append(text)
                return super()._match(source, ref, text)

        ref = Reference("origin", ("class",))
        for origin in (["a," * 5000] * 25, ["a"] * 50_000):
            tried.clear()
            Counting([], ["pack"]).follow(self._row("Rage", origin=origin), [ref])
            assert len(tried) == 2000

    def test_an_entry_has_a_size(self):
        document = {"content_types": {"spell": {"fields": {"name": {"type": "text"}}}}}
        at_most = rulesets.MAX_ENTRY_BYTES - len(json.dumps({"name": ""}))
        rulesets.validate_entry(document, "spell", {"name": "x" * at_most})
        with pytest.raises(rulesets.RulesetError, match="at most 256 KB"):
            rulesets.validate_entry(document, "spell", {"name": "x" * (at_most + 1)})
