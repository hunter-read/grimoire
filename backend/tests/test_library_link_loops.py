"""A link in the library that leads back to itself is listed and refused, not a 500.

``Path.resolve()`` raises ``RuntimeError`` on a symlink loop, and ``os.DirEntry.is_dir()``
raises ``OSError`` (ELOOP) for one. Only someone with access to the library's
filesystem can make such a link; the scanner already skips it.
"""
import base64
import os
import shutil
import uuid

import pytest

from backend.config import LIBRARY_PATH

pytestmark = pytest.mark.skipif(not hasattr(os, "symlink"), reason="needs symlinks")


@pytest.fixture
def looped_folder():
    name = f"Loop-{uuid.uuid4().hex[:8]}"
    folder = os.path.join(LIBRARY_PATH, "books", name)
    os.makedirs(folder)
    with open(os.path.join(folder, "real.txt"), "w") as fh:
        fh.write("x")
    os.symlink("selfloop", os.path.join(folder, "selfloop"))
    # Two links leading to each other.
    os.symlink("cycle-b", os.path.join(folder, "cycle-a"))
    os.symlink("cycle-a", os.path.join(folder, "cycle-b"))
    yield f"books/{name}"
    shutil.rmtree(folder, ignore_errors=True)


@pytest.fixture
def looped_frame():
    name = f"Frames-{uuid.uuid4().hex[:8]}"
    folder = os.path.join(LIBRARY_PATH, "tokens", name)
    os.makedirs(folder)
    open(os.path.join(folder, ".frames-container"), "w").close()
    os.symlink("ring.png", os.path.join(folder, "ring.png"))
    yield f"tokens/{name}/ring.png"
    shutil.rmtree(folder, ignore_errors=True)


def test_browsing_a_folder_holding_a_loop_lists_it_as_a_broken_link(
    client, admin_headers, looped_folder
):
    resp = client.get(f"/api/files/browse?path={looped_folder}", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    entries = {e["name"]: e for e in resp.json()["entries"]}
    assert entries["real.txt"]["is_dir"] is False
    for name in ("selfloop", "cycle-a", "cycle-b"):
        assert entries[name]["is_dir"] is False and entries[name]["broken_link"] is True


@pytest.mark.parametrize("inside", ["selfloop", "cycle-a", "selfloop/child"])
def test_browsing_into_the_loop_is_not_found(client, admin_headers, looped_folder, inside):
    resp = client.get(f"/api/files/browse?path={looped_folder}/{inside}", headers=admin_headers)
    assert resp.status_code == 404, resp.text


def test_a_folder_cannot_be_made_over_a_loop(client, admin_headers, looped_folder):
    resp = client.post(
        "/api/files/folder",
        json={"parent": looped_folder, "name": "selfloop"},
        headers=admin_headers,
    )
    assert resp.status_code == 409, resp.text


def test_archiving_a_folder_holding_a_loop_skips_it(client, admin_headers, looped_folder):
    resp = client.get(
        f"/api/downloads/archive?type=library_folder&folder={looped_folder}",
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    import io
    import zipfile

    names = zipfile.ZipFile(io.BytesIO(resp.content)).namelist()
    assert any(n.endswith("real.txt") for n in names)
    assert not any("selfloop" in n for n in names)


def test_a_looped_token_frame_is_not_found(client, player_headers, looped_frame):
    frame_id = base64.urlsafe_b64encode(looped_frame.encode()).decode().rstrip("=")
    resp = client.get(f"/api/token-frames/{frame_id}/file", headers=player_headers)
    assert resp.status_code == 404
