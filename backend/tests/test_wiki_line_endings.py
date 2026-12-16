"""Wiki bodies are stored with \\n line endings, and read the same with \\r\\n.

The editor sends \\n, but a body sent through the API or imported from a Windows
or Obsidian file may carry \\r\\n. Every write stores \\n endings, and the fence
grammar takes a \\r before a closing line's end in case one reaches it anyway,
so a code fence, a heading or a ||secret|| reads the same either way.
"""

import io
import time
import uuid
import zipfile

import pytest

from backend.config import SessionLocal
from backend.models import WikiPage, WikiPageRevision, WikiTemplate
from backend.models.wiki_history import WikiTrashedPage
from backend.routers.campaigns._helpers import strip_gm_secrets
from backend.routers.campaigns._schemas import WikiPageCreate, WikiPageUpdate
from backend.routers.campaigns._wiki_records import _split_frontmatter, parse_markdown_file
from backend.text.wiki_bodies import normalize_newlines
from backend.text.wikilinks import FENCE_RE, extract_headings, parse_page_links

_ER = "```mermaid\nerDiagram\n  KING ||--o{ HEIR : has\n```"

# (body, text that must not reach a player). Each is the shape of a case in
# test_campaign_schedule_helpers.TestStripGmSecrets.
_SECRET_CASES = [
    (f"# Plot\n\n{_ER}\n\nThe heir is missing. ||The steward murdered the heir.||\n", "steward"),
    ("visible ||hidden|| tail", "hidden"),
    (f"{_ER}\n\nThe duke ||is a vampire|| indeed.", "vampire"),
    ("Intro\n||The vault code is\n```\nSWORDFISH\n|| public tail\n", "SWORDFISH"),
    ("```\nPublic intro\n||\n```mermaid\nflowchart LR\n  A --> Vault\n```\n||\nOutro\n", "Vault"),
    ("a ||secret|| b\n\n```\nx || y\n```", "secret"),
    ("```mermaid\nflowchart LR\n  A --> B\n  ||B --> Traitor||\n```", "Traitor"),
    ("a\n||\n```\nx || y\n```\n||\nb", "x || y"),
    ("- ```js\n  a || b\n  ```\n\nThe ||mole|| waits.", "mole"),
    ("> ~~~\n> a || b\n> ~~~\n\nThe ||mole|| waits.", "mole"),
    (f"{_ER}\n\nThe\u2028duke ||is a vampire|| indeed.", "vampire"),
    ("a\u2029||secret|| b\n\n```\nx || y\n```", "secret"),
]


def uid():
    return uuid.uuid4().hex[:8]


class TestNormalizeNewlines:
    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("a\r\nb", "a\nb"),
            ("a\rb", "a\nb"),
            ("a\r\r\nb", "a\n\nb"),
            ("a\nb", "a\nb"),
            ("", ""),
        ],
    )
    def test_each_line_ending_becomes_a_newline(self, raw, expected):
        assert normalize_newlines(raw) == expected

    @pytest.mark.parametrize("model", [WikiPage, WikiTemplate, WikiPageRevision, WikiTrashedPage])
    def test_every_wiki_body_column_stores_newlines(self, model):
        row = model(body="a\r\nb\rc")
        assert row.body == "a\nb\nc"
        row.body = "x\r\n"
        assert row.body == "x\n"
        row.body = None
        assert row.body is None

    def test_a_page_save_reads_its_body_and_base_body_with_newlines(self):
        assert WikiPageCreate(title="t", body="a\r\nb").body == "a\nb"
        update = WikiPageUpdate(body="a\r\nb", base_body="c\r\nd")
        assert (update.body, update.base_body) == ("a\nb", "c\nd")
        assert WikiPageUpdate().body is None


class TestCrlfBodies:
    @pytest.mark.parametrize("body, secret", _SECRET_CASES)
    def test_a_secret_is_stripped_whatever_the_line_endings(self, body, secret):
        assert secret not in strip_gm_secrets(body)
        assert secret not in strip_gm_secrets(body.replace("\n", "\r\n"))

    def test_a_fence_closes_on_a_line_ending_in_cr(self):
        body = "```\r\n[[Inside]]\r\n```\r\n[[Outside]]\r\n"
        assert [m.group(0) for m in FENCE_RE.finditer(body)] == ["```\r\n[[Inside]]\r\n```\r"]
        assert [link.title for link in parse_page_links(body)] == ["Outside"]

    # Lines end at \n alone, as in wikiFences.ts (wikiFences.test.ts has the
    # same rows): a fence neither closes nor opens at U+2028, U+2029 or a lone
    # \r, on either side.
    @pytest.mark.parametrize("end", ["\u2028", "\u2029", "\r"])
    def test_a_fence_does_not_close_at_another_line_break(self, end):
        body = "```\n[[Inside]]\n```" + end + "[[After]]"
        assert [m.span() for m in FENCE_RE.finditer(body)] == [(0, len(body))]
        assert parse_page_links(body) == []

    @pytest.mark.parametrize("end", ["\u2028", "\u2029", "\r"])
    def test_a_fence_does_not_open_after_another_line_break(self, end):
        body = "text" + end + "```\n[[Out]]\n"
        assert list(FENCE_RE.finditer(body)) == []
        assert [link.title for link in parse_page_links(body)] == ["Out"]

    def test_headings_read_the_same_with_crlf(self):
        body = "# Top ##\n\ntext\n\n```\n# code\n```\n## Sub"
        assert extract_headings(body.replace("\n", "\r\n")) == extract_headings(body)


class TestHeadings:
    @pytest.mark.parametrize(
        "line, text",
        [
            ("## Balanced ##", "Balanced"),
            ("# C#", "C"),
            ("# # of coin", "# of coin"),
            ("# ###", "#"),
            ("#  ", ""),
            ("### Title \t#  ", "Title"),
        ],
    )
    def test_closing_hashes_and_spaces_are_dropped(self, line, text):
        assert extract_headings(line) == [{"text": text, "level": line.index(" ")}]

    def test_a_lone_hash_and_space_is_no_heading(self):
        assert extract_headings("# ") == []

    def test_a_long_run_of_spaces_reads_quickly(self):
        start = time.perf_counter()
        headings = extract_headings("# a" + " " * 50_000 + "x")
        assert time.perf_counter() - start < 1
        assert headings == [{"text": "a" + " " * 50_000 + "x", "level": 1}]


class TestFrontmatter:
    def test_a_long_run_of_newlines_reads_quickly(self):
        start = time.perf_counter()
        fm, body = _split_frontmatter("---" + "\n" * 200_000)
        assert time.perf_counter() - start < 1
        assert fm == {}

    def test_frontmatter_after_a_blank_line_still_reads(self):
        assert _split_frontmatter("---\n\ntitle: A\n---\n\nbody\n") == ({"title": "A"}, "body\n")

    def test_split_frontmatter_gives_back_newlines(self):
        assert _split_frontmatter("---\r\ntitle: A\r\n---\r\nx\r\ny") == ({"title": "A"}, "x\ny")
        assert _split_frontmatter("plain\r\ntext") == ({}, "plain\ntext")

    def test_a_crlf_file_reads_as_its_lf_twin(self):
        text = "---\ntitle: Keep\nvisibility: group\n---\n# Heading\n\nBody\n"
        assert parse_markdown_file("a.md", text.replace("\n", "\r\n")) == parse_markdown_file(
            "a.md", text
        )


@pytest.fixture()
def cid(client, gm_headers, player_headers, player_id):
    c = client.post(
        "/api/campaigns",
        json={"name": f"Line endings {uid()}", "is_gm_campaign": True},
        headers=gm_headers,
    ).json()
    client.post(f"/api/campaigns/{c['id']}/invite", json={"user_id": player_id}, headers=gm_headers)
    client.patch(
        f"/api/campaigns/{c['id']}/members/{player_id}",
        json={"status": "accepted"},
        headers=player_headers,
    )
    return c["id"]


_CRLF_PLOT = _SECRET_CASES[0][0].replace("\n", "\r\n")


def _stored(page_id):
    db = SessionLocal()
    try:
        return db.get(WikiPage, page_id).body
    finally:
        db.close()


class TestWritePaths:
    def test_a_created_page_is_stored_with_newlines(self, client, gm_headers, player_headers, cid):
        resp = client.post(
            f"/api/campaigns/{cid}/wiki",
            json={"title": "Plot", "body": _CRLF_PLOT, "visibility": "group"},
            headers=gm_headers,
        )
        assert resp.status_code == 201, resp.text
        pid = resp.json()["id"]
        assert "\r" not in _stored(pid)
        seen = client.get(f"/api/campaigns/{cid}/wiki/{pid}", headers=player_headers).json()["body"]
        assert "steward" not in seen
        assert "The heir is missing." in seen

    def test_an_update_and_its_base_body_compare_with_newlines(self, client, gm_headers, cid):
        pid = client.post(
            f"/api/campaigns/{cid}/wiki",
            json={"title": f"P {uid()}", "body": "one\ntwo"},
            headers=gm_headers,
        ).json()["id"]
        resp = client.patch(
            f"/api/campaigns/{cid}/wiki/{pid}",
            json={"body": "one\r\ntwo\r\nthree", "base_body": "one\r\ntwo"},
            headers=gm_headers,
        )
        assert resp.status_code == 200, resp.text
        assert _stored(pid) == "one\ntwo\nthree"

    def test_a_crlf_markdown_import_is_stored_with_newlines(
        self, client, gm_headers, player_headers, cid
    ):
        text = "---\nvisibility: group\n---\n" + _SECRET_CASES[0][0]
        resp = client.post(
            f"/api/campaigns/{cid}/wiki/import",
            files={"file": ("plot.md", text.replace("\n", "\r\n").encode(), "text/markdown")},
            headers=gm_headers,
        )
        assert resp.status_code == 201, resp.text
        page = resp.json()["pages"][0]
        assert page["title"] == "Plot"
        assert "\r" not in _stored(page["id"])
        seen = client.get(f"/api/campaigns/{cid}/wiki/{page['id']}", headers=player_headers)
        assert "steward" not in seen.json()["body"]

    def test_a_template_and_the_page_made_from_it_store_newlines(self, client, gm_headers, cid):
        resp = client.post(
            f"/api/campaigns/{cid}/wiki/templates",
            json={"name": f"T {uid()}", "body": "# Title\r\n\r\nLine one\r\nLine two"},
            headers=gm_headers,
        )
        assert resp.status_code in (200, 201), resp.text
        tid = resp.json()["id"]
        db = SessionLocal()
        try:
            assert "\r" not in db.get(WikiTemplate, tid).body
        finally:
            db.close()
        used = client.post(f"/api/campaigns/{cid}/wiki/templates/{tid}/use", headers=gm_headers)
        assert used.status_code in (200, 201), used.text
        assert "\r" not in _stored(used.json()["pages"][0]["id"])


_BOM_MD = "\ufeff---\ntitle: Marked\nvisibility: group\n---\nBody\n"


class TestByteOrderMark:
    def test_a_markdown_import_keeps_its_front_matter(self, client, gm_headers, cid):
        resp = client.post(
            f"/api/campaigns/{cid}/wiki/import",
            files={"file": ("notes.md", _BOM_MD.encode(), "text/markdown")},
            headers=gm_headers,
        )
        assert resp.status_code == 201, resp.text
        page = resp.json()["pages"][0]
        assert (page["title"], page["visibility"]) == ("Marked", "group")

    def test_a_zipped_markdown_import_keeps_its_front_matter(self, client, gm_headers, cid):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("Vault/notes.md", _BOM_MD.encode())
        resp = client.post(
            f"/api/campaigns/{cid}/wiki/import",
            files={"file": ("vault.zip", buf.getvalue(), "application/zip")},
            headers=gm_headers,
        )
        assert resp.status_code == 201, resp.text
        assert "Marked" in [p["title"] for p in resp.json()["pages"]]

    def test_a_picked_folder_keeps_its_front_matter(self, client, gm_headers, cid):
        resp = client.post(
            f"/api/campaigns/{cid}/wiki/import",
            files=[("files", ("notes.md", _BOM_MD.encode(), "text/markdown"))],
            data={"paths": ["Vault/notes.md"]},
            headers=gm_headers,
        )
        assert resp.status_code == 201, resp.text
        assert "Marked" in [p["title"] for p in resp.json()["pages"]]

    def test_uploaded_templates_keep_their_front_matter(self, client, gm_headers, cid):
        resp = client.post(
            f"/api/campaigns/{cid}/wiki/templates/upload",
            files={"file": ("t.md", _BOM_MD.encode(), "text/markdown")},
            headers=gm_headers,
        )
        assert resp.status_code in (200, 201), resp.text
        assert resp.json()["name"] == "Marked"
        assert not resp.json()["body"].startswith("\ufeff")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("zipped/zipped.md", _BOM_MD.encode())
        resp = client.post(
            f"/api/campaigns/{cid}/wiki/templates/upload",
            files={"file": ("t.zip", buf.getvalue(), "application/zip")},
            headers=gm_headers,
        )
        assert resp.status_code in (200, 201), resp.text
        assert resp.json()["name"] == "Marked"
