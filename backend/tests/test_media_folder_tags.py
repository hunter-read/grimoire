"""Tags go on folders the gallery has, and on nothing else.

A record under any other path would be listed and searched forever without
naming anything.
"""
import uuid

import pytest

from backend.config import SessionLocal
from backend.models import AudioFolder, GenericMap, MapFolder, Model3DFolder, TokenFolder

from .conftest import make_audio, make_game_system, make_map, make_model3d, make_token

GALLERIES = [
    ("map", make_map, MapFolder, "maps", "png"),
    ("token", make_token, TokenFolder, "tokens", "png"),
    ("audio", make_audio, AudioFolder, "audio", "mp3"),
    ("model", make_model3d, Model3DFolder, "models", "stl"),
]


def _name() -> str:
    return f"Folder {uuid.uuid4().hex[:8]}"


def _recorded(model, path) -> bool:
    db = SessionLocal()
    try:
        return db.query(model).filter_by(path=path).first() is not None
    finally:
        db.close()


@pytest.mark.parametrize("kind, make, model, root, ext", GALLERIES)
class TestEveryGallery:
    def test_a_folder_with_files_and_one_above_it(
        self, client, gm_headers, kind, make, model, root, ext
    ):
        name = _name()
        make(relative_path=f"{root}/{name}/Inner/a.{ext}")
        for path in (name, f"{name}/Inner"):
            resp = client.patch(
                f"/api/{kind}-folders", json={"path": path, "tags": ["Cave"]}, headers=gm_headers
            )
            assert resp.status_code == 200, resp.text
            assert resp.json() == {"path": path, "tags": ["cave"]}

    def test_one_it_has_not_got(self, client, gm_headers, kind, make, model, root, ext):
        name = _name()
        make(relative_path=f"{root}/{name}/a.{ext}")
        for path in (
            _name(), name.lower(), name[:-1], f"{name}/", f"/{name}", f"{name}/Inner",
            f"{root}/{name}", f"{root.upper()}/{name}",
        ):
            resp = client.patch(
                f"/api/{kind}-folders", json={"path": path, "tags": ["cave"]}, headers=gm_headers
            )
            assert resp.status_code == 404, f"{path}: {resp.text}"
            assert not _recorded(model, path)

    def test_one_holding_only_variants(self, client, gm_headers, kind, make, model, root, ext):
        name, other = _name(), _name()
        main = make(relative_path=f"{root}/{name}/a.{ext}")
        make(relative_path=f"{root}/{other}/a night.{ext}", variant_parent_id=main.id)
        resp = client.patch(
            f"/api/{kind}-folders", json={"path": other, "tags": ["cave"]}, headers=gm_headers
        )
        assert resp.status_code == 200, resp.text

    def test_one_named_like_a_shelf_or_the_collection(
        self, client, gm_headers, kind, make, model, root, ext
    ):
        """The gallery keeps the collection in front of these, and groups them under it."""
        name = _name()
        make(relative_path=f"{root}/Armory/{name}/a.{ext}")
        make(relative_path=f"{root}/{root}/{name}/a.{ext}")
        for path in (root, f"{root}/Armory/{name}", f"{root}/{root}/{name}"):
            resp = client.patch(
                f"/api/{kind}-folders", json={"path": path, "tags": ["cave"]}, headers=gm_headers
            )
            assert resp.status_code == 200, f"{path}: {resp.text}"

    def test_many_at_once_are_all_saved_or_none(
        self, client, gm_headers, kind, make, model, root, ext
    ):
        name, missing = _name(), _name()
        make(relative_path=f"{root}/{name}/a.{ext}")

        def save(*paths):
            return client.post(
                f"/api/{kind}-folders/bulk",
                json={"folders": [{"path": p, "tags": ["cave"]} for p in paths]},
                headers=gm_headers,
            )

        resp = save(name, missing)
        assert resp.status_code == 404 and missing in resp.json()["detail"]
        assert not _recorded(model, name)
        assert save(name).json()["folders"] == [{"path": name, "tags": ["cave"]}]


def test_an_emptied_folder_can_still_be_cleared(client, gm_headers):
    name = _name()
    m = make_map(relative_path=f"maps/{name}/a.png")
    body = {"path": name, "tags": ["cave"]}
    assert client.patch("/api/map-folders", json=body, headers=gm_headers).status_code == 200
    db = SessionLocal()
    try:
        db.query(GenericMap).filter_by(id=m.id).delete()
        db.commit()
    finally:
        db.close()
    resp = client.patch("/api/map-folders", json={"path": name, "tags": []}, headers=gm_headers)
    assert resp.status_code == 200, resp.text


def test_a_shelf_folder_kept_from_a_gm_is_not_there(client, gm_headers, admin_headers):
    system = make_game_system(name=_name(), access_level="admin")
    path = f"books/{system.name}/Maps"
    make_map(relative_path=f"{path}/a.png", source_system_id=system.id)
    body = {"path": path, "tags": ["cave"]}
    assert client.patch("/api/map-folders", json=body, headers=gm_headers).status_code == 404
    assert client.patch("/api/map-folders", json=body, headers=admin_headers).status_code == 200
    # Having a record does not tell it apart.
    assert client.patch("/api/map-folders", json=body, headers=gm_headers).status_code == 404


def test_loose_files_have_the_root_for_a_folder(client, gm_headers):
    make_map(relative_path=f"maps/{uuid.uuid4().hex}.png")
    # The gallery sends the name it shows the group under.
    for path in ("", "(Root)"):
        resp = client.patch("/api/map-folders", json={"path": path, "tags": []}, headers=gm_headers)
        assert resp.status_code == 200, resp.text


def test_the_folders_are_read_once_for_any_number_of_entries(
    client, gm_headers, monkeypatch
):
    from backend.services import tag_service

    names = [_name() for _ in range(5)]
    db = SessionLocal()
    try:
        db.add_all(MapFolder(path=name, tags=["cave"]) for name in names)
        db.commit()
    finally:
        db.close()
    made = []
    build = tag_service.FolderResolver.__init__

    def counted(self, *args, **kwargs):
        made.append(self)
        build(self, *args, **kwargs)

    monkeypatch.setattr(tag_service.FolderResolver, "__init__", counted)
    resp = client.post(
        "/api/map-folders/bulk",
        json={"folders": [{"path": name, "tags": []} for name in names]},
        headers=gm_headers,
    )
    assert resp.status_code == 200, resp.text
    assert len(made) <= 2
