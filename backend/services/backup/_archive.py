"""Building a backup archive: a consistent DB snapshot plus user-authored files.

On PostgreSQL the archive holds the files only: the database lives on another
server and is backed up with that server's own tools (pg_dump, snapshots), which
the manifest and the backups page both say.
"""
import json
import os
import sqlite3
import tempfile
import threading
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Iterator, Optional

from ... import config
from ...file_locks import FileLock
from ...models.dialect import is_postgres
from ...config import (
    ARMY_ROSTER_DIR,
    AUDIO_COVER_DIR,
    BOOK_COVER_DIR,
    BRANDING_DIR,
    CAMPAIGN_UPLOAD_DIR,
    CHARACTER_IMAGE_DIR,
    CHARACTER_PORTRAIT_DIR,
    DB_PATH,
    SYSTEM_COVER_DIR,
    VERSION,
    logger,
)
from ._config import backup_settings
from ._os_cache import ArchiveCacheRelease, IncompleteCopyError, drop_cached
from ._store import BackupRecord, prune_backups, record_for

MANIFEST_NAME = "details.json"
DB_ARCHIVE_NAME = "grimoire.db"

# Directories copied into the archive, as (absolute source, name inside the zip).
# Only user-authored files that no rescan could rebuild are included. Thumbnails
# and page_cache are deliberately absent: both regenerate on demand, and the
# page cache alone can run to many GB.
ASSET_DIRS: tuple[tuple[str, str], ...] = (
    (CAMPAIGN_UPLOAD_DIR, "campaign_uploads"),
    (CHARACTER_PORTRAIT_DIR, "character_portraits"),
    (CHARACTER_IMAGE_DIR, "character_images"),
    (SYSTEM_COVER_DIR, "system_covers"),
    (AUDIO_COVER_DIR, "audio_covers"),
    (BOOK_COVER_DIR, "book_covers"),
    (BRANDING_DIR, "branding"),
    (ARMY_ROSTER_DIR, "army_rosters"),
)

# One backup at a time. Creating a backup holds a read lock on the database for
# the length of the snapshot, and two concurrent runs would race on retention
# pruning as well. The thread lock covers this process; the file lock the other
# workers, whose manual and scheduled backups would otherwise overlap.
_lock = threading.Lock()
LOCK_NAME = ".backup.lock"


def snapshot_database(destination: str) -> None:
    """Write a consistent, compacted copy of the SQLite database to `destination`.

    The database runs in WAL mode, where a plain file copy can capture a torn
    state: committed pages may still live in the -wal file, and the copy has no
    way to know which. ``VACUUM INTO`` reads the database under one read
    transaction, WAL included, which is why `cp` is not a valid substitute here.

    It also writes only live rows. A page-for-page copy (the online backup API)
    carries whatever deleted or overwritten data still sits in free pages and in
    the gaps inside pages - a token replaced long ago, a deleted note - and a
    backup is exactly the file that leaves the server (issue #583).
    """
    source = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        source.execute("VACUUM INTO ?", (destination,))
    finally:
        source.close()


def _add_directory(copier: ArchiveCacheRelease, source: str, arc_root: str) -> int:
    """Add a directory tree to the archive. Returns the number of files added.

    Files go in through ``copier``, so the backup does not leave the files it
    read sitting in memory (see ``_os_cache``). A file that cannot be opened is
    skipped; one that fails partway in raises ``IncompleteCopyError``, which
    abandons the backup rather than keep a cut-off copy of it.
    """
    if not os.path.isdir(source):
        return 0
    added = 0
    for dirpath, _dirnames, filenames in os.walk(source):
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            # Skip anything that vanished mid-walk (a concurrent delete) or is
            # not a regular file — a dangling symlink would otherwise raise and
            # abort the whole backup.
            if not os.path.isfile(full):
                continue
            arcname = os.path.join(arc_root, os.path.relpath(full, source))
            try:
                copier.add_file(full, arcname)
            except IncompleteCopyError:
                raise
            except OSError as exc:
                logger.warning(f"Backup: skipping unreadable file {full}: {exc}")
                continue
            added += 1
    return added


def create_backup(db: Any, trigger: str = "manual") -> BackupRecord:
    """Create a backup archive and prune old ones. Returns the new backup.

    `trigger` is recorded in the manifest so a restore can tell a scheduled
    archive from one an operator took by hand.
    """
    if not _lock.acquire(blocking=False):
        raise RuntimeError("A backup is already running.")
    try:
        with _worker_lock():
            return _create_backup(db, trigger)
    finally:
        _lock.release()


@contextmanager
def _worker_lock() -> Iterator[None]:
    """Hold the backup's file lock, or raise when another worker has it.

    A lock file that can't be opened at all is logged and skipped rather than
    blocking every backup: the thread lock still covers this worker.
    """
    lock = FileLock(os.path.join(config.DATA_PATH, LOCK_NAME))
    try:
        acquired = lock.acquire(blocking=False)
    except OSError as e:
        logger.warning(f"Backup could not open its lock file: {e}")
        acquired = None
    if acquired is False:
        raise RuntimeError("A backup is already running.")
    try:
        yield
    finally:
        lock.release()


def _create_backup(db: Any, trigger: str) -> BackupRecord:
    config = backup_settings(db)
    os.makedirs(config.directory, exist_ok=True)

    created = datetime.now(timezone.utc)
    # Colons are illegal in filenames on Windows and awkward everywhere, so the
    # timestamp is compact: grimoire-backup-20260821T140355Z.zip
    stamp = created.strftime("%Y%m%dT%H%M%SZ")
    filename = f"grimoire-backup-{stamp}.zip"
    final_path = os.path.join(config.directory, filename)

    # Assemble into a temp file in the same directory, then rename into place.
    # A partially written .zip must never appear in the listing, and rename is
    # atomic within a filesystem.
    fd, temp_path = tempfile.mkstemp(
        prefix=".grimoire-backup-", suffix=".zip.part", dir=config.directory
    )
    os.close(fd)

    try:
        counts: dict[str, int] = {}
        with zipfile.ZipFile(
            temp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
        ) as zf:
            copier = ArchiveCacheRelease(zf)
            postgres = is_postgres(db)
            if not postgres:
                # The database goes through a temp file rather than straight
                # into the zip: VACUUM INTO needs a real path to write to.
                with tempfile.TemporaryDirectory(prefix="grimoire-db-snap-") as snap_dir:
                    snapshot = os.path.join(snap_dir, DB_ARCHIVE_NAME)
                    snapshot_database(snapshot)
                    # Only the snapshot is dropped from the system's file
                    # cache. The live database stays cached, though VACUUM INTO
                    # just read all of it: the app reads it all the time, and
                    # every query would otherwise go to disk until it is
                    # cached again.
                    copier.add_file(snapshot, DB_ARCHIVE_NAME)

            for source, arc_root in ASSET_DIRS:
                counts[arc_root] = _add_directory(copier, source, arc_root)

            manifest = {
                "app": "grimoire",
                "version": VERSION,
                "created_at": created.isoformat().replace("+00:00", "Z"),
                "trigger": trigger,
                "database_engine": "postgresql" if postgres else "sqlite",
                "contents": {
                    "database": None if postgres else DB_ARCHIVE_NAME,
                    "directories": counts,
                },
                # Stated in the archive itself so anyone opening it later knows
                # what it does not carry, without needing the docs to hand.
                "excludes": [
                    *(
                        ["database (PostgreSQL; back it up with pg_dump or your "
                         "database server's own backups)"]
                        if postgres
                        else []
                    ),
                    "library (mounted read-only; back it up separately)",
                    "thumbnails (regenerated on demand)",
                    "page_cache (regenerated on demand)",
                ],
            }
            zf.writestr(MANIFEST_NAME, json.dumps(manifest, indent=2))

        # Flushed before the rename, so an archive under its final name is
        # always complete on disk, and a failed flush leaves only the temp file
        # for the handler below. The app never reads the archive back, so it
        # is dropped from the system's file cache as well.
        drop_cached(temp_path, flush=True)
        os.replace(temp_path, final_path)
    except BaseException:
        # Includes KeyboardInterrupt/SystemExit: a half-written archive must
        # never survive, whatever ended the run.
        if os.path.exists(temp_path):
            try:
                os.unlink(temp_path)
            except OSError:
                pass
        raise

    size = os.path.getsize(final_path)
    logger.info(f"Backup created: {filename} ({size / 1024 / 1024:.1f} MB, {trigger})")

    pruned = prune_backups(config)
    if pruned:
        logger.info(f"Backup retention removed {len(pruned)} old backup(s).")

    record = record_for(final_path)
    if record is None:  # pragma: no cover - the file was just written
        raise RuntimeError("Backup was written but could not be read back.")
    return record


def read_manifest(path: str) -> Optional[dict]:
    """Return the parsed manifest from a backup archive, or None if unreadable."""
    try:
        with zipfile.ZipFile(path) as zf:
            with zf.open(MANIFEST_NAME) as fh:
                data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return None
