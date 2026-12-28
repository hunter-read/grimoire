"""A page's session date is a date, however the page is saved."""
import io
import json
import zipfile

import pytest

from backend.config import SessionLocal
from backend.models import WikiPage
from backend.tests._tables import make_table

NOT_DATES = ["2026-01-01\ntitle: x", "next Tuesday", "2026-13-01", "20260101", " 2026-01-01", "26-1-1"]


@pytest.fixture
def table(client, admin_headers):
    return make_table(client, admin_headers)


def _session(table, **fields):
    return table.page(table.owner, page_type="session", **fields)


def _store(page_id, value):
    """What an older version let through."""
    db = SessionLocal()
    try:
        db.query(WikiPage).filter_by(id=page_id).update({"session_date": value})
        db.commit()
    finally:
        db.close()


def _import(table, name, content):
    return table.client.post(
        table.url("/wiki/import"),
        files={"file": (name, content, "application/octet-stream")},
        headers=table.owner.headers,
    )


def _export(table, fmt):
    resp = table.client.get(
        table.url(f"/wiki/export?format={fmt}"), headers=table.owner.headers
    )
    assert resp.status_code == 200, resp.text
    return resp


@pytest.mark.parametrize("value", NOT_DATES)
def test_anything_else_is_refused(table, value):
    page = _session(table, session_date="2026-01-01")
    refused = table.call("PATCH", f"/wiki/{page['id']}", table.owner, 400, session_date=value)
    assert refused["detail"] == "session_date must be YYYY-MM-DD"
    table.call("POST", "/wiki", table.owner, 400, title="x", session_date=value)
    assert table.get(f"/wiki/{page['id']}", table.owner)["session_date"] == "2026-01-01"


def test_a_date_can_be_changed_and_cleared(table):
    page = f"/wiki/{_session(table)['id']}"
    for sent, kept in (("2026-02-28", "2026-02-28"), ("", None)):
        table.call("PATCH", page, table.owner, session_date=sent)
        assert table.get(page, table.owner)["session_date"] == kept


def test_a_page_with_an_old_bad_one_can_still_be_saved(table):
    page = _session(table)["id"]
    _store(page, "next Tuesday")
    table.call("PATCH", f"/wiki/{page}", table.owner, body="x", session_date="next Tuesday")
    table.call("PATCH", f"/wiki/{page}", table.owner, 400, session_date="next Wednesday")
    table.call("PATCH", f"/wiki/{page}", table.owner, session_date="2026-01-07")


def test_importing_one_names_the_page(table):
    before = len(table.get("/wiki", table.owner))
    markdown = _import(table, "a.md", b"---\ntitle: Opening\nsession_date: someday\n---\nHi")
    pages = [{"title": "Fine"}, {"title": "Opening", "session_date": NOT_DATES[0]}]
    as_json = _import(table, "a.json", json.dumps({"grimoire_wiki_version": 1, "pages": pages}).encode())
    for resp in (markdown, as_json):
        assert resp.status_code == 400, resp.text
        assert resp.json()["detail"] == "Page 'Opening': session_date must be YYYY-MM-DD"
    # None of a file is kept when one of its pages is refused.
    assert len(table.get("/wiki", table.owner)) == before


def test_an_export_adds_no_lines_of_its_own(table):
    page = _session(table, title="Opening", body="Hi")["id"]
    _store(page, "2026-01-01\ntitle: Somebody else's")
    with zipfile.ZipFile(io.BytesIO(_export(table, "md").content)) as archive:
        text = "".join(archive.read(n).decode() for n in archive.namelist() if n.endswith(".md"))
    assert "Somebody else" not in text and "session_date" not in text
    [exported] = _export(table, "json").json()["pages"]
    assert exported["session_date"] is None


def test_a_date_kept_in_another_form_is_exported_in_full(table):
    page = _session(table)["id"]
    _store(page, "20260107")
    [exported] = _export(table, "json").json()["pages"]
    assert exported["session_date"] == "2026-01-07"


@pytest.mark.parametrize("fmt,name", [("md", "wiki.zip"), ("json", "wiki.json")])
def test_a_date_survives_export_and_import(client, admin_headers, table, fmt, name):
    _session(table, title="Opening", session_date="2026-01-07")
    exported = _export(table, fmt).content
    other = make_table(client, admin_headers)
    assert _import(other, name, exported).status_code < 300
    [page] = other.get("/wiki", other.owner)
    assert page["session_date"] == "2026-01-07"
