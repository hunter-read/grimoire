"""``tags.json`` folder-tag application across the library tree.

A ``tags.json`` file in a media folder (maps/tokens/audio) or a book system dir
maps relative keys to tag lists; on every scan those tags are (re)applied to the
matching folder/file/system records. Split out of ``scan.py`` (issue #152).
"""
import os
import json
import logging
from pathlib import Path
from typing import Any, Iterator, Optional

from sqlalchemy.orm import Session

from .. import library_links
from ..filenames import is_undecodable
from ..models import (
    Model3D,
    Model3DFolder,
    Audio,
    AudioFolder,
    GameSystem,
    GenericMap,
    MapFolder,
    Token,
    TokenFolder,
)
from ..models.game_types import GAME_TYPE_TTRPG, GAME_TYPE_WARGAME
from ..services import tag_service
from ..services.browse.paths import own_gallery_key
from .categories import slugify
from .metadata import resolve_armory_dir, resolve_collection_dir

logger = logging.getLogger("grimoire.indexer")


def _load_tags_json(folder_path: str) -> dict:
    """Read and parse tags.json from folder_path.

    Returns a dict mapping relative keys to tag lists.  Returns {} on any
    error or if the file does not exist.
    """
    tags_file = Path(folder_path) / "tags.json"
    if not tags_file.exists():
        return {}
    try:
        raw = json.loads(tags_file.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            logger.warning(f"tags.json at {folder_path} must be a JSON object - skipped")
            return {}
        result = {}
        for key, val in raw.items():
            if isinstance(val, list):
                # Keep the entered casing (dedupe by lowercased key). It becomes
                # the default display for a brand-new tag; the tag service never
                # overwrites an existing tag's display, so a rescan is safe.
                seen: set[str] = set()
                normalized = []
                for t in val:
                    stripped = str(t).strip()
                    lowered = stripped.lower()
                    if lowered and lowered not in seen:
                        seen.add(lowered)
                        normalized.append(stripped)
                result[key] = normalized
        return result
    except Exception as exc:
        logger.warning(f"tags.json at {folder_path} could not be parsed: {exc}")
        return {}


def _apply_folder_tags(
    session: Session,
    folder_model: type,
    folder_rel: str,
    tags: list[str],
    resource_type: str,
) -> None:
    """Additively apply ``tags.json`` tags to a folder record.

    The library is read-only, so ``tags.json`` only *adds* tags: catalog rows are
    registered (new tags keep their entered casing, existing displays are left
    alone) and the folder's stored internal keys are the union of what's there and
    the new keys — user-set folder tags are never removed by a rescan.
    """
    internals = tag_service.register_folder_tags(session, tags, category=resource_type)
    record = session.query(folder_model).filter_by(path=folder_rel).first()
    if record:
        existing = [tag_service.normalize_internal(t) for t in (record.tags or [])]
        merged = list(existing)
        for key in internals:
            if key not in merged:
                merged.append(key)
        record.tags = merged
    else:
        session.add(folder_model(path=folder_rel, tags=internals))


def _within_scope(path: Path, scope_dir: Path | None) -> bool:
    """Return True if `path` is the scope dir or lives under it (or scope is None)."""
    if scope_dir is None:
        return True
    try:
        return path == scope_dir or scope_dir in path.parents
    except Exception:
        return False


def _folders_with_tags_json(section_dir: Path) -> Iterator[str]:
    """Every folder under ``section_dir`` holding a ``tags.json``, in walk order."""
    for root, dirs, files in library_links.walk(section_dir):
        # Names that are not UTF-8 were already reported by the walk that
        # skipped them, and a folder path holding one cannot be queried.
        dirs[:] = [d for d in dirs if not d.startswith(".") and not is_undecodable(d)]
        if "tags.json" in files:
            yield root


def _apply_tags_from_library(
    library_path: str,
    session: Session,
    scope_dir: Path | None = None,
    tags_dirs: Optional[dict[str, list[str]]] = None,
) -> None:
    """Apply tags declared in tags.json files throughout the library tree.

    When `scope_dir` is given, only tags.json files within that subtree are applied.

    ``tags_dirs`` is what a scan passes: the folders its walks found a
    ``tags.json`` in, per section. Those are read and the media tree is not
    walked again. Without it the tree is walked to find them.
    """
    library = Path(library_path)

    _section_models: dict[str, tuple[Any, Any]] = {
        "maps": (MapFolder, GenericMap),
        "tokens": (TokenFolder, Token),
        "models": (Model3DFolder, Model3D),
        "audio": (AudioFolder, Audio),
    }
    # Section name → shared-tag resource_type (issue #235).
    _section_resource = {
        "maps": "map",
        "tokens": "token",
        "audio": "audio",
        "models": "model",
    }
    for section in ("maps", "tokens", "audio", "models"):
        section_dir = resolve_collection_dir(library, section)
        if not section_dir.exists():
            continue
        # Skip sections the scope doesn't touch (scope under section, or == section).
        if scope_dir is not None and not _within_scope(scope_dir, section_dir):
            continue

        folder_model, file_model = _section_models[section]

        roots = (
            tags_dirs.get(section, [])
            if tags_dirs is not None
            else _folders_with_tags_json(section_dir)
        )
        for root in roots:
            if not _within_scope(Path(root), scope_dir):
                continue

            tag_map = _load_tags_json(root)
            if not tag_map:
                continue

            root_path = Path(root)

            for key, tags in tag_map.items():
                if not tags:
                    continue

                rtype = _section_resource[section]
                if key == ".":
                    folder_rel = own_gallery_key(section, os.path.relpath(root, section_dir))
                    _apply_folder_tags(session, folder_model, folder_rel, tags, rtype)
                    logger.debug(f"tags.json: folder {folder_rel} += {tags}")
                else:
                    target = root_path / key
                    if target.is_dir():
                        folder_rel = own_gallery_key(
                            section, os.path.relpath(target, section_dir)
                        )
                        _apply_folder_tags(session, folder_model, folder_rel, tags, rtype)
                        logger.debug(f"tags.json: folder {folder_rel} += {tags}")
                    else:
                        file_rel = os.path.relpath(target, library_path)
                        record = session.query(file_model).filter_by(relative_path=file_rel).first()
                        if record:
                            # Additive: tags.json only adds item tags (issue #235).
                            tag_service.add_resource_tags(session, rtype, record.id, tags)
                            logger.debug(f"tags.json: file {file_rel} += {tags}")
                        else:
                            logger.debug(f"tags.json: no record found for {file_rel}")

    # --- books/ and armory/ (system-level tags only) ---
    shelves = (
        (resolve_collection_dir(library, "books"), GAME_TYPE_TTRPG),
        (resolve_armory_dir(library), GAME_TYPE_WARGAME),
    )
    for books_dir, game_type in shelves:
        if not books_dir.exists() or (
            scope_dir is not None and not _within_scope(scope_dir, books_dir)
        ):
            continue
        for system_dir in sorted(books_dir.iterdir()):
            if (
                not system_dir.is_dir()
                or system_dir.name.startswith(".")
                or is_undecodable(system_dir.name)
            ):
                continue
            # System-level tags only matter when the scope includes this system dir.
            if scope_dir is not None and not _within_scope(scope_dir, system_dir):
                continue

            tag_map = _load_tags_json(str(system_dir))
            if not tag_map or "." not in tag_map:
                continue

            tags = tag_map["."]
            if not tags:
                continue

            system_slug = slugify(system_dir.name)
            system = (
                session.query(GameSystem)
                .filter_by(slug=system_slug, game_type=game_type)
                .first()
            )
            if system:
                # Additive: tags.json only adds system tags (issue #235).
                tag_service.add_resource_tags(session, "system", system.id, tags)
                logger.debug(f"tags.json: system {system_dir.name} += {tags}")

    session.commit()
