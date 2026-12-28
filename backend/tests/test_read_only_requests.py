"""The suite-wide check that reading writes nothing (see ``_read_only_requests.py``).

The check itself runs in every test. These make sure it would notice.
"""
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from backend.api_keys import READ_ONLY
from backend.config import get_db
from backend.main import app
from backend.route_table import endpoint_routes
from backend.tests import _read_only_requests as guard


@pytest.fixture
def tried():
    """Ask an app with one route to rename a user; what the check says."""

    def ask(method, statement="UPDATE users SET display_name = :v WHERE id = :v", **route):
        def handler(db=Depends(get_db)):
            db.execute(text(statement), {"v": "nobody"})
            db.rollback()

        small = FastAPI()
        small.add_api_route("/thing", handler, methods=[method], **route)
        small.add_middleware(guard._Scope)
        assert TestClient(small).request(method, "/thing").status_code == 200
        return guard.take()

    return ask


def test_a_get_that_writes_is_found(tried):
    [found] = tried("GET")
    assert found.startswith("GET /thing ran: UPDATE users SET display_name")


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM books WHERE id = :v",
        "INSERT INTO tags (id) SELECT id FROM tags WHERE id = :v AND 1 = 0",
        "UPDATE books SET title = title, is_missing = is_missing WHERE id = :v",
    ],
)
def test_whatever_kind_of_write_it_is(tried, statement):
    assert len(tried("GET", statement)) == 1


def test_a_post_may_write_unless_it_is_marked_read_only(tried):
    assert tried("POST") == []
    [found] = tried("POST", openapi_extra=READ_ONLY)
    assert found.startswith("POST /thing ran:")


def test_what_any_request_notes_is_allowed(tried):
    assert tried("GET", "SELECT id FROM users WHERE id = :v") == []
    assert tried("GET", "UPDATE users SET last_active_at = NULL WHERE id = :v") == []


@pytest.mark.parametrize(
    "statement,write",
    [
        ("SELECT 1", None),
        ("INSERT INTO tags (id) VALUES (?)", ("tags", None)),
        ("INSERT OR IGNORE INTO tags (id) VALUES (?)", ("tags", None)),
        ('DELETE FROM "tags" WHERE id = ?', ("tags", None)),
        ("UPDATE books SET is_missing=?, updated_at=? WHERE id = ?",
         ("books", {"is_missing", "updated_at"})),
        ("UPDATE share_links SET use_count=(share_links.use_count + %(n)s) "
         "WHERE share_links.id = %(id)s", ("share_links", {"use_count"})),
    ],
)
def test_statements_are_read_as_either_database_writes_them(statement, write):
    assert guard.write_in(statement) == write


def test_the_exceptions_are_routes_the_app_has():
    paths = {route.path for route in endpoint_routes(app.routes) if "GET" in route.methods}
    assert set(guard._LINKS) <= paths
