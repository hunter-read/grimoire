"""MCP's personal tools, and what a permission is worth over MCP (issue #1162)."""
import json
import pathlib
import re

import pytest

from backend.config import SessionLocal
from backend.mcp_server import prompts, resources
from backend.mcp_server.tools import TOOLS, permission_levels
from backend.models import User, UserTheme
from backend.services import themes as svc
from backend.services.theme_palettes import BUILT_IN_PALETTES, effective_palettes
from backend.tests._mcp import call, call_error, make_key, mcp_test_client, result_of

GRIMOIRE, CODEX = BUILT_IN_PALETTES["grimoire"], BUILT_IN_PALETTES["codex"]


@pytest.fixture(scope="module")
def mcp_client():
    with mcp_test_client() as c:
        yield c


@pytest.fixture(scope="module")
def key(client, admin_headers):
    return make_key(client, admin_headers, {"personal": "read"})


@pytest.fixture
def appearance(client, admin_headers, admin_id):
    """Sets the admin's theme through the API; puts the defaults back after."""

    def choose(document=None, **selection):
        if document:
            resp = client.post("/api/themes", json=document, headers=admin_headers)
            assert resp.status_code == 200, resp.text
        resp = client.put("/api/themes/selection", json=selection, headers=admin_headers)
        assert resp.status_code == 200, resp.text

    yield choose
    db = SessionLocal()
    try:
        db.query(UserTheme).filter_by(user_id=admin_id).delete()
        db.query(User).filter_by(id=admin_id).update({"theme_mode": None, "theme_id": None})
        db.commit()
    finally:
        db.close()


def theme_of(c, key):
    res = call(c, key, "get_theme", {})
    assert res["isError"] is False, res
    # The same object twice: for clients with structured results, and without.
    assert json.loads(res["content"][0]["text"]) == res["structuredContent"]
    return res["structuredContent"]


class TestGetTheme:
    def test_the_default_theme(self, mcp_client, key):
        assert theme_of(mcp_client, key) == {
            "id": "",
            "name": "Grimoire",
            "mode": "dark",
            "colors": GRIMOIRE,
        }

    def test_a_bundled_theme_and_mode(self, mcp_client, key, appearance):
        appearance(theme_id="codex", mode="system")
        found = theme_of(mcp_client, key)
        assert (found["id"], found["name"], found["mode"]) == ("codex", "Codex", "system")
        assert found["colors"] == CODEX

    def test_an_installed_theme_is_laid_over_its_palette(self, mcp_client, key, appearance):
        appearance(
            {
                "id": "tide",
                "name": "Tide",
                "app_mode": "codex",
                "variants": {"light": {"accent": "#004488"}, "dark": {"accent": "#88ccff"}},
            },
            theme_id="tide",
            mode="light",
        )
        found = theme_of(mcp_client, key)
        assert (found["id"], found["name"], found["mode"]) == ("tide", "Tide", "light")
        assert found["colors"] == {
            "light": {**CODEX["light"], "accent": "#004488"},
            "dark": {**CODEX["dark"], "accent": "#88ccff"},
        }

    def test_a_theme_that_is_gone_reads_as_the_default(self, mcp_client, key, admin_id, appearance):
        db = SessionLocal()
        try:
            db.query(User).filter_by(id=admin_id).update({"theme_id": "uninstalled"})
            db.commit()
        finally:
            db.close()
        found = theme_of(mcp_client, key)
        assert (found["id"], found["name"], found["colors"]) == ("", "Grimoire", GRIMOIRE)

    def test_only_with_personal(self, mcp_client, client, admin_headers, key):
        assert [t["name"] for t in result_of(mcp_client, key, "tools/list")["tools"]] == [
            "get_theme"
        ]
        other = make_key(client, admin_headers, {"books": "read"})
        assert "'personal'" in call_error(mcp_client, other, "get_theme", {})


class TestPalettes:
    @pytest.mark.parametrize("app_mode", svc.APP_MODES)
    @pytest.mark.parametrize("mode", svc.THEME_MODES)
    def test_the_copy_matches_the_stylesheet(self, app_mode, mode):
        root = pathlib.Path(__file__).resolve().parents[2]
        css = (root / "frontend/src/index.css").read_text(encoding="utf-8")
        scope = "" if app_mode == "grimoire" else f"[data-app-mode='{app_mode}']"
        start = css.index(f":root{scope}[data-theme='{mode}'] {{")
        block = re.sub(r"/\*.*?\*/", "", css[start : css.index("}", start)], flags=re.S)
        assert BUILT_IN_PALETTES[app_mode][mode] == dict(re.findall(r"--p-([\w-]+):\s*([^;]+);", block))
        assert set(BUILT_IN_PALETTES[app_mode][mode]) == set(svc.THEME_TOKENS)

    def test_a_one_palette_theme_applies_in_both_modes(self):
        found = effective_palettes("grimoire", {"light": {"accent": "#123456"}})
        assert found["dark"] == {**GRIMOIRE["dark"], "accent": "#123456"}
        assert found["light"] == {**GRIMOIRE["light"], "accent": "#123456"}


class TestPermissionLevels:
    def test_what_each_role_can_use(self):
        assert permission_levels("player")["books"] == ["none", "read"]
        assert permission_levels("gm")["books"] == ["none", "read", "write"]
        assert permission_levels("player")["personal"] == ["none", "read", "write"]
        assert "maps" not in permission_levels("admin")
        assert permission_levels("nobody") == {}

    def test_read_does_something_wherever_a_tool_writes(self):
        """The bug itself: Read offered on a permission only a write tool used."""
        reads = {t.permission for t in TOOLS.values() if t.read_only}
        assert {t.permission for t in TOOLS.values()} == reads

    def test_resources_and_prompts_need_nothing_a_tool_does_not(self):
        used = set(permission_levels("admin"))
        assert {r.permission for r in resources.TEMPLATES} <= used
        assert {p.permission for p in prompts.PROMPTS.values()} <= used

    def test_the_permission_list_carries_them(self, client, admin_headers):
        rows = client.get("/api/api-keys/permissions", headers=admin_headers).json()
        by_id = {row["id"]: row["mcp_levels"] for row in rows}
        assert by_id["personal"] == ["none", "read", "write"]
        assert by_id["search"] == ["none", "read"]
        assert by_id["maps"] == []
