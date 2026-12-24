"""One rule for a username an account is given: trimmed, 2-100 characters, no
control characters - on create, on converting a guest, and at setup."""
import uuid

import pytest

from backend.usernames import USERNAME_MAX_LENGTH, clean_username

# A NUL is dropped from a JSON body before validation, which leaves one character.
# Characters that show nothing would let two usernames look the same.
ZERO_WIDTH_SPACE, ZWJ, RLO, BRAILLE_BLANK = chr(0x200B), chr(0x200D), chr(0x202E), chr(0x2800)
BAD = [
    "", "   ", "a", " a ", "a\x00", "tab\there", "x" * (USERNAME_MAX_LENGTH + 1),
    "admin" + ZERO_WIDTH_SPACE, "ad" + ZWJ + "min", RLO + "nimda", BRAILLE_BLANK * 3,
    "admin" + BRAILLE_BLANK,
]
BAD_IDS = [
    "empty", "blank", "one", "one-padded", "nul", "tab", "too-long",
    "zero-width-space", "zwj", "bidi-override", "blank-looking", "trailing-blank",
]


@pytest.mark.parametrize("name", BAD, ids=BAD_IDS)
def test_create_refuses_an_unusable_name(client, admin_headers, name):
    resp = client.post("/api/users", json={"username": name, "role": "player"}, headers=admin_headers)
    assert resp.status_code == 422, resp.text


def test_two_blank_names_are_both_refused(client, admin_headers):
    for name in ("", "   "):
        assert client.post(
            "/api/users", json={"username": name}, headers=admin_headers
        ).status_code == 422


def test_create_trims_the_name(client, admin_headers):
    name = f"trim{uuid.uuid4().hex[:6]}"
    resp = client.post("/api/users", json={"username": f"  {name}  "}, headers=admin_headers)
    assert resp.status_code == 201, resp.text
    assert resp.json()["username"] == name


@pytest.mark.parametrize("name", BAD, ids=BAD_IDS)
def test_converting_a_guest_refuses_an_unusable_name(client, admin_headers, gm_headers, name):
    client.patch("/api/settings", json={"guest_access_enabled": True}, headers=admin_headers)
    campaign = client.post(
        "/api/campaigns", json={"name": "Names", "is_gm_campaign": True}, headers=gm_headers
    ).json()["id"]
    guest = client.post(
        f"/api/campaigns/{campaign}/guests", json={"nickname": "Ivy"}, headers=gm_headers
    ).json()
    resp = client.post(
        f"/api/users/{guest['user_id']}/convert",
        json={"username": name, "password": "supersecret1"},
        headers=admin_headers,
    )
    assert resp.status_code == 422, resp.text


def test_the_rule_itself():
    assert clean_username("  Ada ") == "Ada"
    assert clean_username("x" * USERNAME_MAX_LENGTH) == "x" * USERNAME_MAX_LENGTH
    for name in BAD:
        with pytest.raises(ValueError):
            clean_username(name)


def test_oidc_skips_a_claim_that_would_make_a_hidden_username():
    from backend.routers.oidc._usernames import _new_username

    assert _new_username(["admin" + ZERO_WIDTH_SPACE, "Ada"], "sub-1") == "Ada"
    assert _new_username([RLO + "nimda"], "abcdef123456") == "oidc-abcdef12"
    assert _new_username(["admin" + BRAILLE_BLANK, "Ada"], "sub-1") == "Ada"


@pytest.mark.parametrize(
    "name",
    [
        # Persian, with a zero-width non-joiner between its two words.
        "".join(map(chr, [0x0639, 0x0644, 0x06CC, 0x200C, 0x0631, 0x0636, 0x0627])),
        "I " + chr(0x2764) + chr(0xFE0F) + " dice",
    ],
    ids=["zwnj", "emoji-selector"],
)
def test_a_name_fit_for_a_display_name_is_refused_with_a_clear_reason(client, admin_headers, name):
    resp = client.post("/api/users", json={"username": name}, headers=admin_headers)
    assert resp.status_code == 422, resp.text
    assert "a display name can have them" in resp.text


def test_a_name_with_nothing_visible_says_so():
    with pytest.raises(ValueError, match="visible character"):
        clean_username(chr(0x0301) * 3)
