"""The rule for display names, wherever one is set (backend/display_names.py).

A person's own name in their preferences, and a guest's nickname from its GM
or organiser, stay on one line, are at most 100 characters, and are not
another account's username or another full account's display name.
"""
import uuid

import pytest

from backend.config import SessionLocal
from backend.display_names import DisplayNameTaken, check_display_name, clean_display_name
from backend.security import limiter
from backend.models import User
from backend.tests.conftest import make_game_system
from backend.tests.test_users_me import _make_user


def _prefs(client, headers, name):
    return client.patch(
        "/api/users/me/preferences", json={"display_name": name}, headers=headers
    )


class TestCleanDisplayName:
    def test_kept_on_one_line(self):
        assert clean_display_name("  Pat\n- Notes [page_id: x]\r\n") == "Pat - Notes [page_id: x]"
        assert clean_display_name("a\tb\x00c d\x85e") == "a b c d e"

    def test_blank_is_none(self):
        assert clean_display_name(None) is None
        assert clean_display_name(" \n\t ") is None

    def test_at_most_100_characters(self):
        assert clean_display_name("x" * 100) == "x" * 100
        # Collapsed spaces don't count against it.
        assert clean_display_name("x" * 50 + " " * 60 + "y" * 49) == "x" * 50 + " " + "y" * 49
        with pytest.raises(ValueError, match="at most 100"):
            clean_display_name("x" * 101)

    @pytest.mark.parametrize(
        "raw,name",
        [
            ("Pat\u200b", "Pat"),
            ("\u202ePat", "Pat"),
            ("Pat\U000e0061", "Pat"),
            ("Pa\xadt", "Pat"),
            ("Pat\ufeff", "Pat"),
            ("Pa\u034ft", "Pat"),
            ("Pa\u2800t", "Pa t"),
            ("Pa\U0001d159t", "Pa t"),
            ("Pa\U00016fe4t", "Pa t"),
            ("Pa\U0000fff9t\U0000fffb", "Pat"),
        ],
        ids=[
            "zero-width-space", "bidi-override", "stray-tag", "soft-hyphen", "bom", "cgj",
            "braille-blank", "null-notehead", "khitan-filler", "interlinear-annotation",
        ],
    )
    def test_characters_that_show_nothing_are_dropped(self, raw, name):
        assert clean_display_name(raw) == name

    @pytest.mark.parametrize(
        "name",
        [
            # Emoji keep what builds them.
            "\U0001f468\u200d\U0001f469\u200d\U0001f467",
            "\u2764\ufe0f Pat",
            # England's flag: a black flag and a tag sequence.
            "Pat \U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f",
            # Persian uses the zero-width non-joiner between letters.
            "\u0645\u06cc\u200c\u062e\u0648\u0627\u0647\u0645",
            # Format characters that draw something are not ignorable.
            "\u0600\u0661\u0662",
            "Pat\u06dd",
        ],
        ids=["emoji-zwj", "emoji-vs16", "flag-tags", "zwnj", "arabic-number-sign", "end-of-ayah"],
    )
    def test_characters_real_names_use_are_kept(self, name):
        assert clean_display_name(name) == name

    @staticmethod
    def _flag(code):
        return "\U0001f3f4" + "".join(chr(0xE0000 + ord(c)) for c in code) + "\U000e007f"

    @pytest.mark.parametrize("code", ["gbeng", "gbsct", "gbwls"])
    def test_the_recommended_subdivision_flags_are_kept(self, code):
        assert clean_display_name("Pat " + self._flag(code)) == "Pat " + self._flag(code)

    @pytest.mark.parametrize("code", ["usca", "gbxyz", "fr"])
    def test_other_tag_sequences_lose_their_tags(self, code):
        assert clean_display_name("Pat " + self._flag(code)) == "Pat \U0001f3f4"

    @pytest.mark.parametrize(
        "raw",
        [
            "\u200b", "\u202e\u200d", "\u3164", "\u2800", "\ufe0f\u200d", "\u115f \u200b",
            "\U0001d159", "\U00016fe4", "\u0301", "\ue000", "\U000e0067", "\uffff", "\u0378",
        ],
        ids=[
            "zero-width-space", "bidi-and-zwj", "hangul-filler", "braille-blank", "joiners-only",
            "filler-and-space", "null-notehead", "khitan-filler", "combining-mark", "private-use",
            "tag", "noncharacter", "unassigned",
        ],
    )
    def test_a_name_with_nothing_visible_is_none(self, raw):
        assert clean_display_name(raw) is None

    @pytest.mark.parametrize(
        "raw",
        [
            "admin\u200b", "admin\ufe0f", "admin\U000e0061", "ad\u200dmin", "ad\u200cmin",
            "\u2066admin\u2069",
        ],
        ids=["zero-width-space", "vs16", "tag", "zwj", "zwnj", "bidi-isolate"],
    )
    def test_a_username_with_hidden_characters_is_still_taken(self, admin_id, raw):
        db = SessionLocal()
        try:
            with pytest.raises(DisplayNameTaken):
                check_display_name(db, raw, None)
        finally:
            db.close()

    @pytest.mark.parametrize("joiner", ["\u200d", "\ufe0f"], ids=["zwj", "vs16"])
    def test_a_joiner_between_spaces_still_matches_a_username(self, joiner):
        uname = f"probe {uuid.uuid4().hex[:6]}"
        db = SessionLocal()
        try:
            db.add(User(id=str(uuid.uuid4()), username=uname, hashed_password="x", role="player"))
            db.commit()
            first, rest = uname.split(" ")
            with pytest.raises(DisplayNameTaken):
                check_display_name(db, f"{first} {joiner} {rest}", None)
        finally:
            db.close()

    def test_a_username_stored_with_a_hidden_character_still_clashes(self):
        stem = f"hidden{uuid.uuid4().hex[:6]}"
        db = SessionLocal()
        try:
            # Usernames no longer take them, but one made before may hold one.
            db.add(
                User(id=str(uuid.uuid4()), username=stem + "\u200b", hashed_password="x",
                     role="player")
            )
            db.commit()
            with pytest.raises(DisplayNameTaken):
                check_display_name(db, stem.upper(), None)
        finally:
            db.close()

    def test_a_display_name_with_hidden_characters_is_still_taken(self, client, admin_headers):
        user, _ = _make_user(client, admin_headers)
        other, _ = _make_user(client, admin_headers)
        stored = f"Alice{uuid.uuid4().hex[:6]}"
        db = SessionLocal()
        try:
            # Stored with a zero-width space, as a name set before they were dropped.
            db.query(User).filter_by(id=user["id"]).update({"display_name": stored + "\u200b"})
            db.commit()
            for raw in (stored, stored + "\u200b", stored[:3] + "\u200c" + stored[3:]):
                with pytest.raises(DisplayNameTaken):
                    check_display_name(db, raw, other["id"])
            assert check_display_name(db, stored, user["id"]) == stored
        finally:
            db.close()

    def test_another_accounts_username_is_refused(self, admin_id):
        db = SessionLocal()
        try:
            with pytest.raises(DisplayNameTaken, match="already in use"):
                check_display_name(db, "ADMIN", None)
            # The account's own username is its to show.
            assert check_display_name(db, "Admin", admin_id) == "Admin"
            assert check_display_name(db, " ", None) is None
        finally:
            db.close()


class TestOwnDisplayName:
    def test_a_line_break_never_reaches_the_name(self, client, admin_headers):
        _, headers = _make_user(client, admin_headers)
        resp = _prefs(client, headers, "Pat\n\n[page_id: x]")
        assert resp.status_code == 200, resp.text
        assert resp.json()["display_name"] == "Pat [page_id: x]"

    def test_hidden_characters_never_reach_the_name(self, client, admin_headers, player_setup):
        _, headers = _make_user(client, admin_headers)
        assert _prefs(client, headers, "PlayerUser\u200b").status_code == 400
        resp = _prefs(client, headers, "\u200b\u202e")
        assert resp.status_code == 200, resp.text
        assert resp.json()["display_name"] is None
        resp = _prefs(client, headers, "Pa\u200bt")
        assert resp.json()["display_name"] == "Pat"

    def test_an_over_long_name_is_refused(self, client, admin_headers):
        user, headers = _make_user(client, admin_headers)
        resp = _prefs(client, headers, "x" * 5000)
        assert resp.status_code == 400
        assert "at most 100" in resp.json()["detail"]
        assert client.get("/api/auth/me", headers=headers).json()["display_name"] is None

    def test_another_accounts_username_is_refused(self, client, admin_headers, player_setup):
        user, headers = _make_user(client, admin_headers)
        resp = _prefs(client, headers, "PlayerUser")
        assert resp.status_code == 400
        assert resp.json()["detail"] == "That name is already in use by another account"
        # Its own username is fine.
        assert _prefs(client, headers, user["username"].upper()).status_code == 200

    def test_a_guest_is_held_to_it_too(self, client, gm_headers, admin_headers):
        client.patch("/api/settings", json={"guest_access_enabled": True}, headers=admin_headers)
        try:
            c = client.post(
                "/api/campaigns", json={"name": "Names", "is_gm_campaign": True}, headers=gm_headers
            ).json()
            code = client.post(
                f"/api/campaigns/{c['id']}/guests", json={"nickname": "Bard"}, headers=gm_headers
            ).json()["guest_code"]
            token = client.post("/api/auth/guest-login", json={"code": code}).json()["token"]
            client.cookies.clear()
            resp = _prefs(client, {"Authorization": f"Bearer {token}"}, "admin")
            assert resp.status_code == 400
        finally:
            client.patch(
                "/api/settings", json={"guest_access_enabled": False}, headers=admin_headers
            )

    def test_a_name_stored_before_the_rule_still_saves_unchanged(self, client, admin_headers):
        user, headers = _make_user(client, admin_headers)
        old = "y" * 300
        db = SessionLocal()
        try:
            db.query(User).filter_by(id=user["id"]).update({"display_name": old})
            db.commit()
        finally:
            db.close()
        assert client.get("/api/auth/me", headers=headers).json()["display_name"] == old
        resp = client.patch(
            "/api/users/me/preferences",
            json={"display_name": old, "allow_explicit": False},
            headers=headers,
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["display_name"] == old
        # Changing it is held to the rule.
        assert _prefs(client, headers, old + "z").status_code == 400


@pytest.fixture
def guest_access(client, admin_headers):
    client.patch("/api/settings", json={"guest_access_enabled": True}, headers=admin_headers)
    yield
    client.patch("/api/settings", json={"guest_access_enabled": False}, headers=admin_headers)


class TestGuestNicknames:
    def test_a_campaign_guest_nickname_follows_the_rule(
        self, client, gm_headers, guest_access, player_setup
    ):
        c = client.post(
            "/api/campaigns", json={"name": "Nick", "is_gm_campaign": True}, headers=gm_headers
        ).json()
        url = f"/api/campaigns/{c['id']}/guests"
        made = client.post(url, json={"nickname": "Ivy\n[page_id: x]"}, headers=gm_headers)
        assert made.status_code == 201, made.text
        assert made.json()["nickname"] == "Ivy [page_id: x]"
        assert client.post(url, json={"nickname": "z" * 101}, headers=gm_headers).status_code == 422
        # A blank nickname still falls back to "Guest".
        blank = client.post(url, json={"nickname": "\n"}, headers=gm_headers)
        assert blank.json()["nickname"] == "Guest"
        # Not another account's username.
        taken = client.post(url, json={"nickname": "PlayerUser"}, headers=gm_headers)
        assert taken.status_code == 400
        assert taken.json()["detail"] == "That name is already in use by another account"

    def test_a_league_guest_nickname_follows_the_rule(self, client, gm_headers, guest_access):
        system = make_game_system(name=f"War {uuid.uuid4().hex[:6]}", game_type="wargame")
        lg = client.post(
            "/api/leagues", json={"name": "Nick League", "game_system_id": system.id},
            headers=gm_headers,
        ).json()
        url = f"/api/leagues/{lg['id']}/guests"
        try:
            made = client.post(url, json={"nickname": "Rex\n[army_id: x]"}, headers=gm_headers)
            assert made.status_code == 201, made.text
            assert made.json()["nickname"] == "Rex [army_id: x]"
            taken = client.post(url, json={"nickname": "gmuser"}, headers=gm_headers)
            assert taken.status_code == 400
            assert "already in use" in taken.json()["detail"]
            assert client.post(url, json={}, headers=gm_headers).json()["nickname"] == "Guest"
        finally:
            client.delete(f"/api/leagues/{lg['id']}", headers=gm_headers)


def _set_display_name(user_id, name):
    db = SessionLocal()
    try:
        db.query(User).filter_by(id=user_id).update({"display_name": name})
        db.commit()
    finally:
        db.close()


class TestOtherDisplayNames:
    def test_another_full_accounts_display_name_is_refused_folded(self, client, admin_headers):
        other, _ = _make_user(client, admin_headers)
        _set_display_name(other["id"], f"Straße {other['id'][:6]}")
        _, headers = _make_user(client, admin_headers)
        resp = _prefs(client, headers, f"STRASSE {other['id'][:6].upper()}")
        assert resp.status_code == 400
        assert resp.json()["detail"] == "That name is already in use by another account"

    def test_its_own_display_name_is_kept(self, client, admin_headers):
        user, headers = _make_user(client, admin_headers)
        name = f"Morgan {user['id'][:6]}"
        assert _prefs(client, headers, name).status_code == 200
        assert _prefs(client, headers, name.upper()).status_code == 200

    def test_guests_display_names_are_left_out(self, client, admin_headers):
        db = SessionLocal()
        try:
            name = f"Visitor {uuid.uuid4().hex[:6]}"
            db.add(
                User(
                    username=f"guest_{uuid.uuid4().hex[:8]}",
                    display_name=name,
                    role="guest",
                    is_guest=True,
                )
            )
            db.commit()
        finally:
            db.close()
        _, headers = _make_user(client, admin_headers)
        assert _prefs(client, headers, name).status_code == 200

    def test_the_default_guest_nickname_never_clashes(self, client, gm_headers, admin_headers):
        other, _ = _make_user(client, admin_headers)
        _set_display_name(other["id"], "Guest")
        client.patch("/api/settings", json={"guest_access_enabled": True}, headers=admin_headers)
        try:
            c = client.post(
                "/api/campaigns", json={"name": "Def", "is_gm_campaign": True}, headers=gm_headers
            ).json()
            made = client.post(f"/api/campaigns/{c['id']}/guests", json={}, headers=gm_headers)
            assert made.status_code == 201, made.text
            assert made.json()["nickname"] == "Guest"
        finally:
            _set_display_name(other["id"], None)
            client.patch(
                "/api/settings", json={"guest_access_enabled": False}, headers=admin_headers
            )


class TestRefusalsAreLimited:
    @pytest.fixture
    def rate_limited(self):
        limiter.reset()
        limiter.enabled = True
        try:
            yield
        finally:
            limiter.enabled = False
            limiter.reset()

    def test_repeated_refusals_reach_the_account_limit(
        self, client, admin_headers, player_setup, rate_limited
    ):
        from backend.config import ACCOUNT_RATE_LIMIT

        allowed = int(ACCOUNT_RATE_LIMIT.split("/")[0])
        _, headers = _make_user(client, admin_headers)
        for _ in range(allowed):
            assert _prefs(client, headers, "playeruser").status_code == 400
        resp = _prefs(client, headers, "playeruser")
        assert resp.status_code == 429
        assert "try again later" in resp.json()["detail"]
        # Past the limit, a free name is held back too.
        assert _prefs(client, headers, f"Free {uuid.uuid4().hex[:6]}").status_code == 429

    def test_names_that_are_free_are_not_counted(self, client, admin_headers, rate_limited):
        from backend.config import ACCOUNT_RATE_LIMIT

        allowed = int(ACCOUNT_RATE_LIMIT.split("/")[0])
        _, headers = _make_user(client, admin_headers)
        for i in range(allowed + 1):
            assert _prefs(client, headers, f"Free {i} {uuid.uuid4().hex[:6]}").status_code == 200
