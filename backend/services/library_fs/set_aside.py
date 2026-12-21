"""Holding a file or folder that is being deleted aside until the commit holds.

A delete has two halves that cannot share a transaction: the rows, which a
COMMIT makes permanent, and the file, which an unlink makes permanent. Whichever
goes first is stranded when the other then fails. Unlinking first loses the
file to a COMMIT that fails afterwards (the database busy past its timeout, a
full disk, a lost connection), leaving its row behind pointing at nothing.
Committing first turns a file that will not go - a read-only mount - from a
refused delete into a silent half of one.

So neither goes first. The file is renamed to a hidden name beside itself: the
same folder, so the same filesystem, so the rename is atomic and fails exactly
where an unlink would. The rows are committed, and only then is the hidden copy
deleted for good. A COMMIT that fails renames it back. The scanner and the file
manager skip dot names, so nothing indexes or lists the copy in between.

Each delete also keeps one note under ``PENDING_DELETE_DIR`` until it is
settled, naming what it holds and the *primary* path whose rows decide its fate
- the file or folder being deleted, which its sidecars follow. A crash between
the rename and the end, or a folder that would not go all the way, leaves the
note behind, and the next scan settles it with :func:`sweep_pending_deletes`:
everything deleted for good once the note says the delete committed. A note
without that mark is from a crash between the rename and the commit, so the
primary's rows decide: back where it was if they are still there, deleted if
they are not. What a committed delete could not remove stays hidden until then
- never back under any name, where a scan would index it again without the
rows and folder access rules the delete removed.
"""
import json
import os
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import or_
from sqlalchemy.orm import Session

from ... import config
from ...config import logger
from ...models import FolderAccessRule
from ...sql_paths import path_at_or_under, path_under
from .constants import ASIDE_PREFIX, COLLECTIONS, LibraryFSError
from .paths import library_root, to_relative


# A note younger than this may belong to a delete still running in another
# worker, between its rename and its commit, so a sweep leaves it alone. A
# commit waits 30 seconds at most for the database; this is comfortably more.
SWEEP_MIN_AGE = 600.0


def is_aside_name(name: str) -> bool:
    """Whether ``name`` is one :class:`SetAside` gave something it is deleting."""
    return name.startswith(ASIDE_PREFIX)


def _absolute(path: Path) -> Path:
    # Not ``resolve()``: a link is held as the link, never what it points at.
    return Path(os.path.abspath(path))


@dataclass
class SetAside:
    """What one delete renamed out of its way, until its commit.

    ``primary`` is the file or folder the delete is about; anything else held
    (its sidecars) follows it when a sweep has to decide.
    """

    primary: Path
    held: list[tuple[Path, Path]] = field(default_factory=list)
    _note: Optional[Path] = field(default=None, init=False)
    _stamp: float = field(default_factory=time.time, init=False)
    _committed: bool = field(default=False, init=False)

    def __post_init__(self) -> None:
        self.primary = _absolute(self.primary)

    def hold(self, path: Path) -> None:
        """Rename ``path`` aside. Raises the ``OSError`` an unlink would have.

        The note names it before the rename, so a crash straight after leaves
        it accounted for.
        """
        path = _absolute(path)
        aside = path.with_name(f"{ASIDE_PREFIX}{uuid.uuid4().hex}")
        self._write_note(self.held + [(path, aside)])
        try:
            os.rename(path, aside)
        except OSError:
            self._write_note(self.held)
            raise
        self.held.append((path, aside))

    def hold_quietly(self, path: Path) -> None:
        """:meth:`hold`, logging a failure instead of raising.

        For a sidecar: it only describes the file being deleted, and aborting
        the delete over a leftover ``.opf`` would be worse than the leftover.
        """
        try:
            self.hold(path)
        except OSError as e:
            if not isinstance(e, FileNotFoundError):
                logger.warning("Could not delete sidecar %s: %s", path, e)

    def restore(self) -> list[Path]:
        """Put everything held back under its own name. Never raises.

        Returns the original paths of what would not go back. Those stay in
        the note, so the next scan tries again.
        """
        stuck: list[tuple[Path, Path]] = []
        for original, aside in reversed(self.held):
            try:
                os.rename(aside, original)
            except OSError as e:
                logger.error(
                    "Could not put %s back after a failed delete (the next scan will try "
                    "again): %s",
                    original,
                    e,
                )
                stuck.append((original, aside))
        self.held.clear()
        self._settle(stuck)
        return [original for original, _aside in stuck]

    def discard(self) -> list[Path]:
        """Delete everything held, for good, once the commit has held. Never raises.

        Returns the original paths of what could not be removed completely (a
        read-only subfolder, say). Their rows are already gone, so what is left
        stays under its hidden name, out of every scan, and stays in the note:
        the next scan tries again.
        """
        stuck: list[tuple[Path, Path]] = []
        for original, aside in self.held:
            try:
                _remove(aside)
            except OSError as e:
                logger.error(
                    "Could not finish deleting %s: %s. What is left stays hidden as %s "
                    "until the next scan tries again.",
                    original,
                    e,
                    aside.name,
                )
                stuck.append((original, aside))
        self.held.clear()
        self._settle(stuck)
        return [original for original, _aside in stuck]

    def mark_committed(self) -> None:
        """Record in the note that the delete committed, before anything is removed.

        From then on a sweep only ever finishes the delete: whatever rows or
        rules name the path later are new, and must not bring the old contents
        back without the rows and folder access rules that went with them.
        """
        self._committed = True
        try:
            self._write_note(self.held)
        except OSError as e:
            logger.error("Could not mark pending-delete note %s as saved: %s", self._note, e)

    def _settle(self, stuck: list[tuple[Path, Path]]) -> None:
        """Keep the note for what is still ``stuck``, or drop it when nothing is."""
        try:
            self._write_note(stuck)
        except OSError as e:
            logger.error("Could not update pending-delete note %s: %s", self._note, e)

    def _write_note(self, items: list[tuple[Path, Path]]) -> None:
        if not items:
            if self._note is not None:
                _drop_note(self._note)
            return
        if self._note is None:
            self._note = Path(config.PENDING_DELETE_DIR) / f"{uuid.uuid4().hex}.json"
        _write_json(self._note, _note_data(self.primary, self._stamp, self._committed, items))


def _note_data(
    primary: Path, stamp: float, committed: bool, items: list[tuple[Path, Path]]
) -> dict[str, Any]:
    return {
        "primary": str(primary),
        "stamp": stamp,
        "committed": committed,
        "items": [[str(original), str(aside)] for original, aside in items],
    }


def commit_or_restore(db: Session, held: SetAside) -> list[Path]:
    """Commit the delete's rows, then delete what ``held`` holds; or put it back.

    A COMMIT that fails rolls the session back, puts every held file and folder
    back under its own name, and raises ``LibraryFSError`` (``io_error``), so the
    caller reports a delete that did not happen with nothing on disk changed.
    Returns what :meth:`SetAside.discard` could not remove.

    A COMMIT can also raise after the server applied it - the connection lost
    on the way back. When rows named the primary path before and none do
    afterwards, that is what happened, and the delete is finished instead. When
    that cannot be checked, everything stays held for the next scan to settle.
    """
    # Asked of the database as committed, from another session: this one has
    # already flushed the deletes, so it would see nothing either way.
    recorded_before = _recorded_elsewhere(held.primary)
    try:
        db.commit()
    except Exception as e:
        try:
            db.rollback()
        except Exception:  # noqa: BLE001 - the check below decides what to do
            logger.exception("Rolling back a failed delete failed too")
        recorded_after = _recorded_elsewhere(held.primary) if recorded_before else False
        if recorded_after is None:
            logger.error(
                "Saving the delete of %s failed, and whether it was saved cannot be told; "
                "the next library scan settles it: %s",
                held.primary,
                e,
            )
            raise LibraryFSError(
                "The delete could not be confirmed; the next library scan finishes or "
                "undoes it",
                code="io_error",
            ) from e
        if recorded_before and not recorded_after:
            logger.warning(
                "The delete of %s was saved although saving it reported an error: %s",
                held.primary,
                e,
            )
            held.mark_committed()
            return held.discard()
        stuck = held.restore()
        logger.error("Saving a delete failed, so it was undone: %s", e)
        if stuck:
            raise LibraryFSError(
                "The delete could not be saved, and some of it could not be put back; "
                "the next library scan will try again",
                code="io_error",
            ) from e
        raise LibraryFSError(
            "The delete could not be saved, so nothing was deleted", code="io_error"
        ) from e
    held.mark_committed()
    return held.discard()


def _recorded_elsewhere(primary: Path) -> Optional[bool]:
    """:func:`_still_recorded` in a session of its own; None when it cannot be asked."""
    try:
        check = config.SessionLocal()
        try:
            return _still_recorded(check, primary)
        finally:
            check.close()
    except Exception:  # noqa: BLE001 - not knowing is an answer here
        logger.exception("Could not check whether %s is still recorded", primary)
        return None


def held_for_good(aside: Path) -> bool:
    """Whether ``aside`` is what a committed delete is still removing.

    Something held by a delete that has not committed - or whose note is gone -
    may yet come back, so it is not known to be on its way out.
    """
    target = str(_absolute(aside))
    for _note, entry in _notes():
        if entry["committed"] and any(held == target for _original, held in entry["items"]):
            return True
    return False


def _notes() -> list[tuple[Path, dict[str, Any]]]:
    """Every readable note, with its contents; an unreadable one is logged and left."""
    directory = Path(config.PENDING_DELETE_DIR)
    if not directory.is_dir():
        return []
    found = []
    for note in sorted(directory.glob("*.json")):
        try:
            entry = json.loads(note.read_text())
            entry = {
                "primary": str(entry["primary"]),
                "stamp": float(entry["stamp"]),
                "committed": bool(entry.get("committed", False)),
                "items": [[str(original), str(aside)] for original, aside in entry["items"]],
            }
        except (OSError, ValueError, KeyError, TypeError) as e:
            logger.warning("Skipping unreadable pending-delete note %s: %s", note, e)
            continue
        found.append((note, entry))
    return found


def sweep_pending_deletes(db: Session, *, min_age: float = SWEEP_MIN_AGE) -> int:
    """Settle the deletes a crash or a stubborn folder left half done.

    For each note at least ``min_age`` seconds old - so a scan straight after a
    restart leaves a fresh one to the first scan ten minutes on: a note marked
    committed is finished, everything it holds deleted for good. One without the
    mark is from a crash before the commit, so the primary's rows decide: when
    rows (or a folder access rule) still name it, the delete never committed and
    everything goes back where it was; otherwise it is deleted. Read-only on
    the database.

    Returns how many notes were settled. One that cannot be settled yet - a
    folder that will not go, or a library volume that is not mounted right now
    - is kept, with whatever is left in it, for the next scan.
    """
    settled = 0
    now = time.time()
    for note, entry in _notes():
        if now - entry["stamp"] < min_age:
            continue
        primary = Path(entry["primary"])
        items = [(Path(original), Path(aside)) for original, aside in entry["items"]]
        if not all(_plausible(original, aside) for original, aside in items):
            logger.warning("Skipping pending-delete note %s: it names unexpected paths", note)
            continue
        committed = entry["committed"]
        keep = not committed and _still_recorded(db, primary)
        guarded = keep and _has_access_rule(db, primary)
        left = [item for item in items if not _settle_item(*item, keep=keep, guarded=guarded)]
        if left:
            try:
                _write_json(note, _note_data(primary, entry["stamp"], committed, left))
            except OSError as e:
                logger.warning("Could not update pending-delete note %s: %s", note, e)
            continue
        _drop_note(note)
        settled += 1
    return settled


def _plausible(original: Path, aside: Path) -> bool:
    """A held item names something set aside beside where it came from, nothing else."""
    return is_aside_name(aside.name) and aside.parent == original.parent


def _settle_item(original: Path, aside: Path, *, keep: bool, guarded: bool = False) -> bool:
    """Put one held item back (``keep``) or delete it. Whether it is settled.

    ``guarded``: a folder access rule names the delete's path. Put back under
    any other name, what it guards would be open to everyone, so then it stays
    hidden instead.
    """
    if not os.path.lexists(aside):
        if _offline(aside):
            # The library or its collection is not mounted right now: not
            # proof the item is gone, so try again next time.
            logger.warning("Cannot see %s right now; leaving its delete for a later scan", aside)
            return False
        if keep and not os.path.lexists(original):
            # Its rows say it should come back, but it is not where it was
            # held - moved off by hand, folder and all? Nothing to put back,
            # and nothing to say it is safe to forget.
            logger.warning(
                "Cannot find %s, held while deleting %s, whose delete was never saved",
                aside,
                original,
            )
            return False
        return True  # Nothing of it is left to settle.
    if keep and guarded and os.path.lexists(original):
        logger.error(
            "Cannot put %s back: something new is at its name, and a folder access rule "
            "guards it there, so under another name it would be open to everyone. It "
            "stays hidden as %s until its name is free.",
            original,
            aside.name,
        )
        return False
    try:
        if keep:
            back = (
                original
                if not os.path.lexists(original)
                else _free_name(original, whole=aside.is_dir() and not aside.is_symlink())
            )
            os.rename(aside, back)
            if back == original:
                logger.info("Put back %s, whose delete was never saved", original)
            else:
                logger.warning(
                    "Put back %s, whose delete was never saved, as %s: something new is "
                    "at its own name",
                    original,
                    back.name,
                )
        else:
            _remove(aside)
            logger.info("Finished deleting %s", original)
    except OSError as e:
        logger.warning("Could not settle the delete of %s yet: %s", original, e)
        return False
    return True


def _offline(path: Path) -> bool:
    """Whether the library, or the collection folder holding ``path``, is missing.

    A volume that is not mounted right now takes that folder with it. Anything
    deeper missing is the library's own business - a folder moved or deleted -
    and says nothing about whether the volume is there.
    """
    try:
        rel = to_relative(path)
    except ValueError:
        # Outside the library (``delete_record`` takes any row): only its own
        # folder can say.
        return not path.parent.is_dir()
    return not (library_root() / rel.split("/", 1)[0]).is_dir()


def _free_name(original: Path, *, whole: bool = False) -> Path:
    """``<name> (restored)<suffix>``, numbered if that is taken too.

    ``whole`` keeps the name in one piece, for a folder: ``Vol. 2 (restored)``,
    not ``Vol (restored). 2``.
    """
    if whole or not original.suffix:
        stem, suffix = original.name, ""
    else:
        stem, suffix = original.stem, original.suffix
    for n in range(1, 1000):
        label = " (restored)" if n == 1 else f" (restored {n})"
        candidate = original.with_name(f"{stem}{label}{suffix}")
        if not os.path.lexists(candidate):
            return candidate
    raise FileExistsError(f"No free name to put {original} back under")


def _relative(path: Path) -> Optional[str]:
    try:
        return to_relative(path)
    except ValueError:
        return None


def _has_access_rule(db: Session, original: Path) -> bool:
    """Whether a folder access rule names ``original``, or a path in it."""
    rel = _relative(original)
    if rel is None:
        return False
    rule = db.query(FolderAccessRule.id).filter(path_at_or_under(FolderAccessRule.path, rel))
    return rule.first() is not None


def _still_recorded(db: Session, original: Path) -> bool:
    """Whether any row or folder access rule still names ``original``, or a path in it."""
    if _has_access_rule(db, original):
        return True
    rel = _relative(original)
    for model in {id(m): m for m in COLLECTIONS.values()}.values():
        if rel is not None:
            match = path_at_or_under(model.relative_path, rel)
        else:
            # A row outside the library (``delete_record`` takes any row) is
            # only known by its absolute path.
            match = or_(model.filepath == str(original), path_under(model.filepath, f"{original}/"))
        if db.query(model.id).filter(match).first():
            return True
    return False


def _remove(aside: Path) -> None:
    if aside.is_dir() and not aside.is_symlink():
        shutil.rmtree(aside)
    else:
        aside.unlink()


def _write_json(note: Path, data: Any) -> None:
    """Write ``note`` whole or not at all: a temporary file, then a rename."""
    note.parent.mkdir(parents=True, exist_ok=True)
    tmp = note.with_name(f".{note.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_text(json.dumps(data))
        os.replace(tmp, note)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _drop_note(note: Path) -> None:
    try:
        note.unlink()
    except FileNotFoundError:
        pass
    except OSError as e:
        logger.warning("Could not remove pending-delete note %s: %s", note, e)
