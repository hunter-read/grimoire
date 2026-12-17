"""Tests for DB initialisation and the tag-normalization migration.

Exercises models/db.py against throwaway SQLite files so the runtime migrations
and tag normalization run end-to-end (including the audio tables).
"""
import json
import os
import tempfile

from alembic import command
from sqlalchemy import create_engine, inspect, text

from backend.models.base import Base
from backend.models.db import (
    _alembic_config,
    _mis_stamped_columns,
    _warn_foreign_key_violations,
    init_db,
    _normalize_tags_in_db,
)

# The root revision (baseline schema); the state an old pre-Alembic install is
# brought to before the post-baseline revisions run.
_BASELINE = "96c733b7c205"


def _alembic_head(path):
    """The current head revision, read from a fresh Alembic config."""
    from alembic.script import ScriptDirectory

    engine = create_engine(f"sqlite:///{path}")
    with engine.connect() as conn:
        cfg = _alembic_config(conn)
    return ScriptDirectory.from_config(cfg).get_current_head()


def _stamped_revision(path):
    engine = create_engine(f"sqlite:///{path}")
    with engine.connect() as conn:
        return conn.execute(text("SELECT version_num FROM alembic_version")).scalar()


def _fresh_db():
    path = os.path.join(tempfile.mkdtemp(), "t.db")
    init_db(path)
    return path


class TestInitDb:
    def test_init_db_creates_audio_tables(self):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            names = {
                r[0]
                for r in conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table'")
                ).fetchall()
            }
        assert "audio" in names
        assert "audio_folders" in names

    def test_init_db_is_idempotent(self):
        # Running init_db twice on the same file must not raise — the runtime
        # migrations all swallow "already exists" errors.
        path = _fresh_db()
        init_db(path)  # second run
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            cnt = conn.execute(text("SELECT COUNT(*) FROM audio")).scalar()
        assert cnt == 0


class TestNormalizeTags:
    # Item tables no longer carry a JSON ``tags`` column (issue #235 moved item
    # tags to the shared-tag tables), so normalization now only runs on the
    # folder tables — these tests exercise that via ``audio_folders``.

    def test_normalizes_folder_table_tags(self):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            conn.execute(
                text(
                    "INSERT INTO audio_folders (id, path, tags) VALUES ('n1', 'Sfx', :tags)"
                ),
                {"tags": json.dumps(["Ambient", "AMBIENT", "  Tavern  "])},
            )
            conn.commit()
            _normalize_tags_in_db(conn)
            raw = conn.execute(text("SELECT tags FROM audio_folders WHERE id='n1'")).scalar()
        assert json.loads(raw) == ["ambient", "tavern"]

    def test_normalizes_audio_folder_tags(self):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            conn.execute(
                text(
                    "INSERT INTO audio_folders (id, path, tags) VALUES ('f1', 'Ambient', :tags)"
                ),
                {"tags": json.dumps(["Soundscape", "soundscape"])},
            )
            conn.commit()
            _normalize_tags_in_db(conn)
            raw = conn.execute(text("SELECT tags FROM audio_folders WHERE id='f1'")).scalar()
        assert json.loads(raw) == ["soundscape"]

    def test_skips_non_list_tags_without_raising(self):
        # A row whose tags column is not a JSON list is skipped silently
        # (covers the `not isinstance(tags, list)` continue branch).
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            conn.execute(
                text("INSERT INTO audio_folders (id, path, tags) VALUES ('n2', 'A2', :tags)"),
                {"tags": json.dumps({"not": "a list"})},
            )
            conn.commit()
            _normalize_tags_in_db(conn)  # must not raise
            raw = conn.execute(text("SELECT tags FROM audio_folders WHERE id='n2'")).scalar()
        assert json.loads(raw) == {"not": "a list"}

    def test_already_normalized_tags_unchanged(self):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            conn.execute(
                text("INSERT INTO audio_folders (id, path, tags) VALUES ('n3', 'A3', :tags)"),
                {"tags": json.dumps(["already", "clean"])},
            )
            conn.commit()
            _normalize_tags_in_db(conn)
            raw = conn.execute(text("SELECT tags FROM audio_folders WHERE id='n3'")).scalar()
        assert json.loads(raw) == ["already", "clean"]

    def test_malformed_json_tags_are_skipped(self, caplog):
        # A tags value that isn't valid JSON triggers the inner except branch,
        # which now logs a warning and leaves the row untouched (rather than
        # silently swallowing the error).
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            conn.execute(
                text("INSERT INTO audio_folders (id, path, tags) VALUES ('n4', 'A4', 'not-json{')")
            )
            conn.commit()
            with caplog.at_level("WARNING", logger="grimoire.db"):
                _normalize_tags_in_db(conn)  # must not raise
            raw = conn.execute(text("SELECT tags FROM audio_folders WHERE id='n4'")).scalar()
        assert raw == "not-json{"
        assert any(
            "skipping tag normalization" in r.message.lower() for r in caplog.records
        )


class TestLegacyUserMigration:
    def test_rebuilds_users_table_with_nullable_password(self):
        """A pre-existing users table with NOT NULL hashed_password is rebuilt so
        the column becomes nullable (needed for OIDC-only accounts)."""
        path = os.path.join(tempfile.mkdtemp(), "legacy.db")
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            conn.execute(
                text(
                    """
                    CREATE TABLE users (
                        id VARCHAR(36) PRIMARY KEY,
                        username VARCHAR(100) NOT NULL UNIQUE,
                        display_name VARCHAR(100),
                        email VARCHAR(254),
                        hashed_password VARCHAR(255) NOT NULL,
                        role VARCHAR(20),
                        allow_explicit BOOLEAN,
                        opds_token VARCHAR(64),
                        oidc_subject VARCHAR(255),
                        created_at DATETIME
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "INSERT INTO users (id, username, hashed_password, role) "
                    "VALUES ('u1', 'admin', 'hash', 'admin')"
                )
            )
            conn.commit()
        engine.dispose()

        # init_db detects the NOT NULL column and rebuilds the table.
        init_db(path)

        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            cols = conn.execute(text("PRAGMA table_info(users)")).fetchall()
            hp = next(c for c in cols if c[1] == "hashed_password")
            assert hp[3] == 0  # notnull is now 0 (nullable)
            # The existing row survived the rebuild.
            assert conn.execute(text("SELECT username FROM users WHERE id='u1'")).scalar() == "admin"


class TestAlembicCutover:
    def test_ancient_prealembic_db_migrates_data_and_schema(self):
        """A minimal early-schema DB (pre-dozens-of-ALTERs) cuts over correctly.

        Verifies the end-to-end upgrade path for a user on a very old version:
        existing rows survive, every later column is added (including is_guest,
        which the users-table rebuild must not drop), missing tables are created,
        the FTS table exists, and the legacy data backfills run. Re-running is a
        no-op (idempotent).
        """
        path = os.path.join(tempfile.mkdtemp(), "ancient.db")
        engine = create_engine(f"sqlite:///{path}")
        with engine.begin() as conn:
            # Early users table: NOT NULL password, before opds/email/oidc/
            # campaign_access/is_guest were added.
            conn.execute(
                text(
                    """
                    CREATE TABLE users (
                        id VARCHAR(36) PRIMARY KEY,
                        username VARCHAR(100) NOT NULL UNIQUE,
                        display_name VARCHAR(100),
                        hashed_password VARCHAR(255) NOT NULL,
                        role VARCHAR(20), allow_explicit BOOLEAN, created_at DATETIME
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "INSERT INTO users (id, username, hashed_password, role, allow_explicit) "
                    "VALUES ('u1', 'admin', 'h', 'admin', 1)"
                )
            )
            # Early campaign_resources with the legacy `shared` flag but no
            # `visibility` column yet.
            conn.execute(
                text(
                    """
                    CREATE TABLE campaign_resources (
                        id VARCHAR(36) PRIMARY KEY,
                        campaign_id VARCHAR(36) NOT NULL,
                        resource_type VARCHAR(20) NOT NULL,
                        resource_id VARCHAR(36) NOT NULL,
                        shared BOOLEAN DEFAULT 0
                    )
                    """
                )
            )
            conn.execute(
                text(
                    "INSERT INTO campaign_resources "
                    "(id, campaign_id, resource_type, resource_id, shared) "
                    "VALUES ('r1', 'c1', 'book', 'b1', 1)"
                )
            )
        engine.dispose()

        init_db(path)
        init_db(path)  # second boot must be a no-op

        engine = create_engine(f"sqlite:///{path}")
        insp = inspect(engine)
        ucols = {c["name"]: c for c in insp.get_columns("users")}
        rcols = {c["name"] for c in insp.get_columns("campaign_resources")}
        tables = set(insp.get_table_names())

        # Existing data survived.
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT username FROM users WHERE id='u1'")
            ).scalar() == "admin"
            # Legacy shared=1 backfilled to visibility='public'.
            assert conn.execute(
                text("SELECT visibility FROM campaign_resources WHERE id='r1'")
            ).scalar() == "public"

        # Schema is fully current.
        assert ucols["hashed_password"]["nullable"] is True
        assert {"opds_token_hash", "email", "oidc_subject", "campaign_access", "is_guest"} <= set(
            ucols
        )
        assert "opds_token" not in ucols
        assert {"visibility", "category_id", "sort_order", "gm_only"} <= rcols
        # Tables absent from the old DB were created; FTS table exists.
        assert {"game_systems", "campaigns", "wiki_pages", "book_search"} <= tables
        assert _stamped_revision(path) == _alembic_head(path)

    def test_fresh_db_upgrades_to_head(self):
        """A brand-new DB runs migrations from the baseline and lands at head."""
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        names = set(inspect(engine).get_table_names())
        assert "alembic_version" in names
        assert "campaigns" in names and "wiki_pages" in names
        assert _stamped_revision(path) == _alembic_head(path)

    def test_fresh_db_matches_metadata_schema(self):
        """The Alembic-built schema matches Base.metadata (no drift)."""
        path = _fresh_db()
        other = os.path.join(tempfile.mkdtemp(), "meta.db")
        meta_engine = create_engine(f"sqlite:///{other}")
        Base.metadata.create_all(meta_engine)

        def app_tables(p):
            insp = inspect(create_engine(f"sqlite:///{p}"))
            # The FTS5 tables and their shadow tables are created by migrations
            # rather than declared as models, so they exist in a migrated
            # database and not in one built from metadata.
            return {
                t
                for t in insp.get_table_names()
                if t != "alembic_version"
                and not t.startswith(("book_search", "book_pages", "content_search"))
            }

        assert app_tables(path) == app_tables(other)

    def test_pre_alembic_db_is_stamped_not_replayed(self):
        """An existing DB with tables but no alembic_version is stamped at head.

        The baseline migration is NOT re-run (which would try to CREATE existing
        tables and fail); existing data survives and the version table appears.
        """
        # Build a "current-schema" DB, then strip the alembic_version table to
        # simulate a database produced by the old imperative system.
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO game_systems (id, name, slug) "
                    "VALUES ('gs1', 'Sys', 'sys')"
                )
            )
            conn.execute(text("DROP TABLE alembic_version"))
        engine.dispose()

        assert "alembic_version" not in set(inspect(engine).get_table_names())

        # Re-init: detects the pre-Alembic DB, replays legacy migrations, stamps.
        init_db(path)

        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT name FROM game_systems WHERE id='gs1'")
            ).scalar() == "Sys"
        assert _stamped_revision(path) == _alembic_head(path)

    def test_pre_alembic_db_still_runs_post_baseline_revisions(self):
        """A pre-Alembic DB gets the columns added *after* the baseline.

        Regression: the cutover used to stamp straight at head, which recorded
        every revision as applied without running any of them. A genuinely old
        database (one whose schema stops at the baseline, rather than the
        already-current DB the other cutover tests use) came out missing every
        column added since — the first one the scanner touched blew up with
        "no such column: game_systems.folder_cover_path".
        """
        # A DB at exactly the baseline schema, with no alembic_version: what an
        # old install looks like on disk.
        path = os.path.join(tempfile.mkdtemp(), "old.db")
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), _BASELINE)
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO game_systems (id, name, slug) VALUES ('gs1', 'Sys', 'sys')")
            )
            conn.execute(text("DROP TABLE alembic_version"))
        engine.dispose()

        init_db(path)

        engine = create_engine(f"sqlite:///{path}")
        cols = {c["name"] for c in inspect(engine).get_columns("game_systems")}
        # Added by 0007, long after the baseline.
        assert "folder_cover_path" in cols
        # Data survived the cutover, and the DB is genuinely at head.
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT name FROM game_systems WHERE id='gs1'")
            ).scalar() == "Sys"
        assert _stamped_revision(path) == _alembic_head(path)
        assert _mis_stamped_columns(engine) == {}

    def test_db_mis_stamped_at_head_is_repaired(self):
        """A DB already broken by the old cutover repairs itself on next boot.

        Installs that upgraded before the fix are stamped at head with columns
        missing, so Alembic considers them done and does nothing. Startup has to
        notice the schema does not match and re-run the skipped revisions.
        """
        path = os.path.join(tempfile.mkdtemp(), "misstamped.db")
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), _BASELINE)
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO game_systems (id, name, slug) VALUES ('gs1', 'Sys', 'sys')")
            )
        # The old bug's exact signature: recorded at head, schema at baseline.
        with engine.connect() as conn:
            command.stamp(_alembic_config(conn), "head")
        engine.dispose()

        engine = create_engine(f"sqlite:///{path}")
        assert "folder_cover_path" not in {
            c["name"] for c in inspect(engine).get_columns("game_systems")
        }
        engine.dispose()

        init_db(path)
        init_db(path)  # repair must be idempotent, not re-run every boot

        engine = create_engine(f"sqlite:///{path}")
        assert "folder_cover_path" in {
            c["name"] for c in inspect(engine).get_columns("game_systems")
        }
        assert _mis_stamped_columns(engine) == {}
        assert _stamped_revision(path) == _alembic_head(path)
        with engine.connect() as conn:
            assert conn.execute(
                text("SELECT name FROM game_systems WHERE id='gs1'")
            ).scalar() == "Sys"

    def test_db_behind_head_is_not_rewound(self):
        """A DB legitimately stamped behind head upgrades forward as usual.

        The repair only applies to a DB claiming to be at head; one that is
        merely out of date must not have its stamp rewound to the baseline.
        """
        path = os.path.join(tempfile.mkdtemp(), "behind.db")
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), _BASELINE)
        engine.dispose()

        assert _stamped_revision(path) == _BASELINE

        init_db(path)

        engine = create_engine(f"sqlite:///{path}")
        assert _stamped_revision(path) == _alembic_head(path)
        assert _mis_stamped_columns(engine) == {}

    def test_baseline_upgrade_and_downgrade(self):
        """The baseline revision upgrades to head and downgrades back to base.

        Downgrading drops every table, proving the revision is reversible.
        """
        from alembic import command

        path = os.path.join(tempfile.mkdtemp(), "reversible.db")
        engine = create_engine(f"sqlite:///{path}")

        with engine.connect() as conn:
            cfg = _alembic_config(conn)
            command.upgrade(cfg, "head")
        assert "campaigns" in set(inspect(engine).get_table_names())

        with engine.connect() as conn:
            cfg = _alembic_config(conn)
            command.downgrade(cfg, "base")
        remaining = {
            t
            for t in inspect(engine).get_table_names()
            if t != "alembic_version"
        }
        assert remaining == set()


class TestOcrQueueMigration:
    """Revision a1f4c2e9b7d0 (ocr_pending/ocr_pages_done) must be recoverable.

    An earlier version of this migration used batch_alter_table, which rebuilds
    the books table through a temporary _alembic_tmp_books table. When a deploy
    was interrupted mid-rebuild, that temp table was left behind and every
    restart crashed with "table _alembic_tmp_books already exists" (the
    migration never committed, so it re-ran forever). These tests pin the
    recovery behaviour.
    """

    def _stuck_at_down_revision(self, path):
        """Build a real DB, then roll it back to the state just before the OCR
        migration: at the down_revision, without the OCR columns."""
        init_db(path)
        engine = create_engine(f"sqlite:///{path}")
        with engine.begin() as conn:
            conn.execute(
                text("UPDATE alembic_version SET version_num='96c733b7c205'")
            )
            conn.execute(text("DROP INDEX IF EXISTS ix_books_ocr_pending"))
            conn.execute(text("ALTER TABLE books DROP COLUMN ocr_pages_done"))
            conn.execute(text("ALTER TABLE books DROP COLUMN ocr_pending"))
        engine.dispose()

    def test_recovers_from_leftover_temp_table(self):
        """A stale _alembic_tmp_books (from an interrupted batch run) must not
        block the migration; the columns and index still land at head."""
        path = os.path.join(tempfile.mkdtemp(), "stuck.db")
        self._stuck_at_down_revision(path)

        engine = create_engine(f"sqlite:///{path}")
        with engine.begin() as conn:
            conn.execute(text("CREATE TABLE _alembic_tmp_books (id VARCHAR(36))"))
        engine.dispose()

        # This previously crashed with "table _alembic_tmp_books already exists".
        init_db(path)

        engine = create_engine(f"sqlite:///{path}")
        insp = inspect(engine)
        cols = {c["name"] for c in insp.get_columns("books")}
        idx = {i["name"] for i in insp.get_indexes("books")}
        tables = set(insp.get_table_names())
        assert {"ocr_pending", "ocr_pages_done"} <= cols
        assert "ix_books_ocr_pending" in idx
        assert "_alembic_tmp_books" not in tables
        assert _stamped_revision(path) == _alembic_head(path)

    def test_upgrade_is_reentrant_after_partial_apply(self):
        """If the columns already exist but the version wasn't stamped (a partial
        apply), re-running must not raise on duplicate columns/index."""
        path = os.path.join(tempfile.mkdtemp(), "partial.db")
        init_db(path)  # fully applies, columns present
        engine = create_engine(f"sqlite:///{path}")
        with engine.begin() as conn:
            # Simulate the version not having been committed while the columns
            # from a prior run are already there.
            conn.execute(
                text("UPDATE alembic_version SET version_num='96c733b7c205'")
            )
        engine.dispose()

        init_db(path)  # must be a clean no-op, not "duplicate column" error

        assert _stamped_revision(path) == _alembic_head(path)


class TestExpandMetadataMigration:
    """Migration 0004: new columns, lookup seeds, and legacy backfill (#202)."""

    def test_new_columns_present(self):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        insp = inspect(engine)
        sys_cols = {c["name"] for c in insp.get_columns("game_systems")}
        book_cols = {c["name"] for c in insp.get_columns("books")}
        assert {
            "genres",
            "dice_materials",
            "system_family",
            "license",
            "year",
            "urls",
            "character_builder_urls",
            "is_one_page",
        } <= sys_cols
        assert {"artists", "genres", "isbn", "version", "language", "month", "day", "urls"} <= book_cols

    def test_lookup_tables_seeded(self):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            genre_count = conn.execute(text("SELECT count(*) FROM genres")).scalar()
            fam_count = conn.execute(text("SELECT count(*) FROM system_families")).scalar()
            cyber = conn.execute(
                text(
                    "SELECT p.name FROM genres g JOIN genres p ON g.parent_id=p.id "
                    "WHERE g.name='Cyberpunk'"
                )
            ).scalar()
        assert genre_count > 0
        assert fam_count > 0
        assert cyber == "Science Fiction"

    def test_legacy_backfill(self):
        """genre → genres, character_builder_url → list, publisher_url → book urls."""
        path = os.path.join(tempfile.mkdtemp(), "legacy.db")
        engine = create_engine(f"sqlite:///{path}")
        # Migrate up to the pre-0004 revision, insert legacy rows, then finish.
        with engine.connect() as conn:
            from alembic import command

            cfg = _alembic_config(conn)
            command.upgrade(cfg, "b2e5d3f0c8a1")
            conn.commit()
        with engine.connect() as conn:
            conn.execute(
                text(
                    "INSERT INTO game_systems (id, name, slug, genre, character_builder_url) "
                    "VALUES ('s1','S','s','Fantasy','http://b')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO books (id, title, filename, filepath, relative_path, publisher_url) "
                    "VALUES ('b1','B','b.pdf','/b.pdf','b.pdf','http://p')"
                )
            )
            conn.commit()
        engine.dispose()

        init_db(path)  # runs 0004 including backfill

        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            g = conn.execute(
                text("SELECT genres, character_builder_urls FROM game_systems WHERE id='s1'")
            ).fetchone()
            b = conn.execute(text("SELECT urls FROM books WHERE id='b1'")).fetchone()
        assert json.loads(g[0]) == ["Fantasy"]
        assert json.loads(g[1])[0]["url"] == "http://b"
        assert json.loads(b[0])[0]["url"] == "http://p"


class TestFolderCoverBookCleanup:
    """Migration b4d90c2e75af: drop books that were really shelf artwork (#372)."""

    def _seed(self):
        """A DB at the revision before the cleanup, holding one system whose
        folder artwork was double-registered as a book, plus two look-alikes
        that must survive: a cover image in a *different* folder, and a genuine
        book whose title happens to be "cover"."""
        path = os.path.join(tempfile.mkdtemp(), "covers.db")
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            from alembic import command

            cfg = _alembic_config(conn)
            command.upgrade(cfg, "c72e5b81a934")
            conn.commit()
        with engine.connect() as conn:
            conn.execute(
                text(
                    "INSERT INTO game_systems (id, name, slug, folder_cover_path) "
                    "VALUES ('s1','Test System','test-system','books/Test System/cover.jpg')"
                )
            )
            rows = [
                # The bogus row: exactly the file claimed as artwork.
                ("bogus", "cover", "cover.jpg", "/lib/books/Test System/cover.jpg"),
                # Same name, deeper in the tree — a real image book.
                ("deep", "cover", "cover.jpg", "/lib/books/Test System/handouts/cover.jpg"),
                # A real PDF that merely shares the title.
                ("pdf", "cover", "cover.pdf", "/lib/books/Test System/cover.pdf"),
            ]
            for bid, title, filename, filepath in rows:
                conn.execute(
                    text(
                        "INSERT INTO books (id, title, filename, filepath, relative_path, "
                        "game_system_id) VALUES (:id,:t,:f,:p,:r,'s1')"
                    ),
                    {"id": bid, "t": title, "f": filename, "p": filepath, "r": filepath[5:]},
                )
            # A one-page container: the artwork was registered as a book on a
            # *child* system invented for it, not on the row holding the cover.
            conn.execute(
                text(
                    "INSERT INTO game_systems (id, name, slug, folder_cover_path) VALUES "
                    "('s2','One-Page RPGs','one-page-rpgs','books/one-page-rpgs/cover.jpg')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO game_systems (id, name, slug, parent_id) "
                    "VALUES ('s3','Cover','one-page-rpgs--cover','s2')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO books (id, title, filename, filepath, relative_path, "
                    "game_system_id) VALUES ('onepage','cover','cover.jpg',"
                    "'/lib/books/one-page-rpgs/cover.jpg','books/one-page-rpgs/cover.jpg','s3')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO users (id, username, role) VALUES ('u1','u','admin')"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO bookmarks (id, user_id, book_id, page_number) "
                    "VALUES ('bm1','u1','bogus',1)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO favorites (id, user_id, item_type, item_id) "
                    "VALUES ('fv1','u1','book','bogus')"
                )
            )
            conn.commit()
        engine.dispose()
        return path

    def test_the_artwork_row_is_deleted_and_look_alikes_are_kept(self):
        path = self._seed()
        init_db(path)

        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            ids = {r[0] for r in conn.execute(text("SELECT id FROM books")).fetchall()}
        assert ids == {"deep", "pdf"}

    def test_a_one_page_containers_artwork_row_is_deleted_too(self):
        """It hangs off an invented child system, so it cannot be found by
        joining on the row that holds folder_cover_path."""
        path = self._seed()
        init_db(path)

        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            gone = conn.execute(
                text("SELECT count(*) FROM books WHERE id='onepage'")
            ).scalar()
        assert gone == 0

    def test_the_deleted_book_leaves_no_bookmarks_or_favorites_behind(self):
        path = self._seed()
        init_db(path)

        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            bookmarks = conn.execute(
                text("SELECT count(*) FROM bookmarks WHERE book_id='bogus'")
            ).scalar()
            favorites = conn.execute(
                text("SELECT count(*) FROM favorites WHERE item_id='bogus'")
            ).scalar()
        assert (bookmarks, favorites) == (0, 0)

    def test_the_system_keeps_its_folder_cover(self):
        """The artwork itself is untouched — only the duplicate book row goes."""
        path = self._seed()
        init_db(path)

        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            cover = conn.execute(
                text("SELECT folder_cover_path FROM game_systems WHERE id='s1'")
            ).scalar()
        assert cover == "books/Test System/cover.jpg"

    def test_a_library_with_no_folder_covers_is_untouched(self):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            conn.execute(
                text(
                    "INSERT INTO books (id, title, filename, filepath, relative_path) "
                    "VALUES ('b1','B','b.pdf','/b.pdf','b.pdf')"
                )
            )
            conn.commit()
        engine.dispose()

        init_db(path)  # re-running must leave the row alone

        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM books")).scalar() == 1


class TestDuplicateGroupsEdgesBackfill:
    """The 0026 backfill, for installs stamped before ``edges`` existed.

    ``edges`` was added to ``duplicate_groups`` inside revision f2a86d31c705,
    after that revision had already shipped and created the table without it.
    Those installs are stamped at f2a86d31c705, so its own backfill branch can
    never run for them - which left every scan failing on INSERT and the groups
    endpoint failing on SELECT, reported to the user as "0 duplicates found".
    """

    def _db_without_edges(self):
        """A current DB rewound to the broken shape: table stamped, column gone."""
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.begin() as conn:
            # SQLite cannot DROP COLUMN on older versions, so rebuild the table
            # exactly as the early build of f2a86d31c705 created it.
            conn.execute(text("DROP TABLE duplicate_groups"))
            conn.execute(
                text(
                    "CREATE TABLE duplicate_groups ("
                    "id VARCHAR(36) NOT NULL PRIMARY KEY, "
                    "scan_id VARCHAR(36) NOT NULL, "
                    "resource_type VARCHAR(20) NOT NULL, "
                    "group_key VARCHAR(64) NOT NULL, "
                    "member_ids JSON, confidence FLOAT, reasons JSON, "
                    "suggested_parent_id VARCHAR(36), suggested_kinds JSON, "
                    "created_at DATETIME)"
                )
            )
            conn.execute(text("UPDATE alembic_version SET version_num = 'f2a86d31c705'"))
        engine.dispose()
        return path

    def _columns(self, path):
        engine = create_engine(f"sqlite:///{path}")
        try:
            return {c["name"] for c in inspect(engine).get_columns("duplicate_groups")}
        finally:
            engine.dispose()

    def test_missing_edges_column_is_added(self):
        path = self._db_without_edges()
        assert "edges" not in self._columns(path)

        init_db(path)

        assert "edges" in self._columns(path)
        assert _stamped_revision(path) == _alembic_head(path)

    def test_existing_rows_survive_the_backfill(self):
        """The column is added, not the table rebuilt: prior findings stay put."""
        path = self._db_without_edges()
        engine = create_engine(f"sqlite:///{path}")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO duplicate_groups "
                    "(id, scan_id, resource_type, group_key, confidence) "
                    "VALUES ('g1', 's1', 'book', 'k1', 1.0)"
                )
            )
        engine.dispose()

        init_db(path)

        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT confidence, edges FROM duplicate_groups WHERE id='g1'")
            ).fetchone()
        engine.dispose()
        assert row[0] == 1.0
        assert row[1] is None  # findings are per-scan; nothing to backfill

    def test_a_current_db_is_left_alone(self):
        """Re-running against a healthy DB is a no-op, not a second ALTER."""
        path = _fresh_db()
        assert "edges" in self._columns(path)
        init_db(path)
        assert "edges" in self._columns(path)


class TestApiKeysMigration:
    """0036 moves the single plaintext stats key into api_keys (issue #489)."""

    def _db_before_api_keys(self, stats_key, admins=("first-admin", "second-admin")):
        """A current DB rewound to just before 0036, holding a stats key row."""
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.begin() as conn:
            conn.execute(text("DROP TABLE api_keys"))
            conn.execute(text("UPDATE alembic_version SET version_num = 'a3f5c7e9b1d2'"))
            for i, admin_id in enumerate(admins):
                conn.execute(
                    text(
                        "INSERT INTO users (id, username, role, created_at) "
                        "VALUES (:id, :id, 'admin', :created)"
                    ),
                    {"id": admin_id, "created": f"2026-01-0{i + 1}00:00:00"},
                )
            conn.execute(
                text(
                    "INSERT INTO users (id, username, role, created_at) "
                    "VALUES ('early-player', 'early-player', 'player', '2025-01-01 00:00:00')"
                )
            )
            if stats_key is not None:
                conn.execute(
                    text("INSERT INTO app_settings (key, value) VALUES ('stats_api_key', :v)"),
                    {"v": stats_key},
                )
        engine.dispose()
        return path

    def _rows(self, path, sql):
        engine = create_engine(f"sqlite:///{path}")
        try:
            with engine.connect() as conn:
                return conn.execute(text(sql)).fetchall()
        finally:
            engine.dispose()

    def test_existing_key_is_hashed_and_granted_stats_read_only(self):
        import hashlib

        legacy = "legacy-stats-key-value-1234567890"
        path = self._db_before_api_keys(legacy)

        init_db(path)

        rows = self._rows(
            path, "SELECT user_id, name, prefix, key_hash, permissions FROM api_keys"
        )
        assert len(rows) == 1
        user_id, name, prefix, key_hash, permissions = rows[0]
        # Owned by the earliest admin - not the earlier player.
        assert user_id == "first-admin"
        assert name == "Stats API key (migrated)"
        assert key_hash == hashlib.sha256(legacy.encode()).hexdigest()
        assert prefix == legacy[:4]
        assert json.loads(permissions) == {"stats": "read"}
        # The plaintext is gone.
        assert not self._rows(path, "SELECT 1 FROM app_settings WHERE key = 'stats_api_key'")
        assert _stamped_revision(path) == _alembic_head(path)

    def test_empty_key_row_is_dropped_without_a_key(self):
        path = self._db_before_api_keys("")
        init_db(path)
        assert not self._rows(path, "SELECT 1 FROM api_keys")
        assert not self._rows(path, "SELECT 1 FROM app_settings WHERE key = 'stats_api_key'")

    def test_key_is_dropped_when_no_admin_can_own_it(self):
        path = self._db_before_api_keys("orphan-key", admins=())
        init_db(path)
        assert not self._rows(path, "SELECT 1 FROM api_keys")
        assert not self._rows(path, "SELECT 1 FROM app_settings WHERE key = 'stats_api_key'")

    def test_no_key_row_creates_just_the_table(self):
        path = self._db_before_api_keys(None)
        init_db(path)
        assert not self._rows(path, "SELECT 1 FROM api_keys")

    def test_upgrade_then_downgrade(self):
        path = self._db_before_api_keys("some-key")
        init_db(path)
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), "a3f5c7e9b1d2")
        assert not inspect(engine).has_table("api_keys")
        engine.dispose()


class TestReindexMovedBooks:
    """Migration 7d2e9b4f1a63: re-queue books a move left with no search text (#503)."""

    # (id, indexed, ocr_pending, index_failed, index_error, has_rows)
    _BOOKS = [
        # Emptied by a move: native text, and OCR-read text.
        ("moved-native", 1, 0, 0, "", False),
        ("moved-ocr", 1, 0, 0, "ocr", False),
        # Healthy: indexed with text.
        ("healthy", 1, 0, 0, "", True),
        # Legitimately empty, so re-reading would change nothing.
        ("image-only", 1, 0, 0, "image-only", False),
        ("no-text", 1, 0, 0, "no-text", False),
        # Work already outstanding or failed - not this migration's to touch.
        ("queued", 0, 1, 0, "", False),
        ("failed", 0, 0, 1, "extraction crashed", False),
    ]

    def _seed(self):
        """A DB one revision behind, holding books in every indexing state."""
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.begin() as conn:
            for bid, indexed, pending, failed, error, has_rows in self._BOOKS:
                conn.execute(
                    text(
                        "INSERT INTO books (id, title, filename, filepath, relative_path, "
                        "indexed, ocr_pending, index_failed, index_error, "
                        "ocr_pages_done, ocr_pages_skipped) "
                        "VALUES (:id, :id, :f, :p, :r, :ix, :pend, :fail, :err, 12, 3)"
                    ),
                    {
                        "id": bid,
                        "f": f"{bid}.pdf",
                        "p": f"/lib/books/{bid}.pdf",
                        "r": f"books/{bid}.pdf",
                        "ix": indexed,
                        "pend": pending,
                        "fail": failed,
                        "err": error,
                    },
                )
                if has_rows:
                    conn.execute(
                        text(
                            "INSERT INTO book_pages (book_id, page_number, content) "
                            "VALUES (:id, 1, 'some text')"
                        ),
                        {"id": bid},
                    )
            conn.execute(text("UPDATE alembic_version SET version_num = 'c4e8a2f6d913'"))
        engine.dispose()
        return path

    def _books(self, path):
        engine = create_engine(f"sqlite:///{path}")
        try:
            with engine.connect() as conn:
                rows = conn.execute(
                    text(
                        "SELECT id, indexed, ocr_pending, index_failed, index_error, "
                        "ocr_pages_done, ocr_pages_skipped FROM books"
                    )
                ).fetchall()
            return {row[0]: tuple(row[1:]) for row in rows}
        finally:
            engine.dispose()

    def test_books_emptied_by_a_move_are_handed_back_to_the_indexer(self):
        path = self._seed()
        init_db(path)

        books = self._books(path)
        assert books["moved-native"] == (0, 0, 0, "", 0, 0)
        assert books["moved-ocr"] == (0, 0, 0, "", 0, 0)
        assert _stamped_revision(path) == _alembic_head(path)

    def test_books_with_text_or_nothing_to_read_are_left_alone(self):
        path = self._seed()
        init_db(path)

        books = self._books(path)
        assert books["healthy"] == (1, 0, 0, "", 12, 3)
        assert books["image-only"] == (1, 0, 0, "image-only", 12, 3)
        assert books["no-text"] == (1, 0, 0, "no-text", 12, 3)
        assert books["queued"] == (0, 1, 0, "", 12, 3)
        assert books["failed"] == (0, 0, 1, "extraction crashed", 12, 3)


class TestBearerTokensAtRest:
    """0047 hashes and seals the OPDS, calendar and share-link tokens (issue #583)."""

    OPDS = "legacy-opds-token-" + "o" * 40
    CALENDAR = "legacy-calendar-token-" + "c" * 20
    SHARE = "legacy-share-token-" + "s" * 24
    # Enough rows that rewriting them splits and rebalances pages: that is what
    # leaves old row images behind in the file (a handful of rows does not).
    CROWD = [f"crowd-opds-token-{i:04d}-" + "x" * 40 for i in range(300)]

    def _db_with_plaintext_tokens(self):
        """A current DB rewound to before 0047, holding one token of each kind."""
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), "9c4d2e7a1f30")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, username, role, created_at, opds_token, calendar_token) "
                    "VALUES ('u1', 'reader', 'gm', '2026-01-01 00:00:00', :o, :c)"
                ),
                {"o": self.OPDS, "c": self.CALENDAR},
            )
            conn.execute(
                text(
                    "INSERT INTO share_links (id, token, user_id, resource_type, resource_id) "
                    "VALUES ('l1', :t, 'u1', 'map', 'm1')"
                ),
                {"t": self.SHARE},
            )
            for i, token in enumerate(self.CROWD):
                conn.execute(
                    text(
                        "INSERT INTO users (id, username, role, created_at, opds_token) "
                        "VALUES (:id, :id, 'player', '2026-01-01 00:00:00', :t)"
                    ),
                    {"id": f"crowd-{i}", "t": token},
                )
        engine.dispose()
        return path

    def _one(self, path, sql):
        engine = create_engine(f"sqlite:///{path}")
        try:
            with engine.connect() as conn:
                return conn.execute(text(sql)).one()
        finally:
            engine.dispose()

    def test_existing_tokens_keep_working_by_their_hash(self):
        from backend import token_vault

        path = self._db_with_plaintext_tokens()
        init_db(path)
        opds_hash, opds_sealed, cal_hash, cal_sealed = self._one(
            path,
            "SELECT opds_token_hash, opds_token_sealed, calendar_token_hash, "
            "calendar_token_sealed FROM users WHERE id = 'u1'",
        )
        # The URLs already handed out match: the same token hashes to the stored value.
        assert opds_hash == token_vault.lookup_hash(self.OPDS)
        assert cal_hash == token_vault.lookup_hash(self.CALENDAR)
        assert token_vault.unseal(opds_sealed) == self.OPDS
        assert token_vault.unseal(cal_sealed) == self.CALENDAR
        share_hash, share_sealed = self._one(
            path, "SELECT token_hash, token_sealed FROM share_links WHERE id = 'l1'"
        )
        assert share_hash == token_vault.lookup_hash(self.SHARE)
        assert token_vault.unseal(share_sealed) == self.SHARE
        assert _stamped_revision(path) == _alembic_head(path)

    def test_the_plaintext_columns_are_gone(self):
        path = self._db_with_plaintext_tokens()
        init_db(path)
        insp = inspect(create_engine(f"sqlite:///{path}"))
        users = {c["name"] for c in insp.get_columns("users")}
        links = {c["name"] for c in insp.get_columns("share_links")}
        assert not {"opds_token", "calendar_token"} & users
        assert "token" not in links
        assert "ix_share_links_token_hash" in {i["name"] for i in insp.get_indexes("share_links")}

    def test_no_plaintext_token_survives_anywhere_in_the_file(self):
        """Not in a column, and not in a freed page a backup would copy either."""
        path = self._db_with_plaintext_tokens()
        init_db(path)
        create_engine(f"sqlite:///{path}").dispose()
        raw = b""
        for suffix in ("", "-wal", "-journal"):
            if os.path.exists(path + suffix):
                with open(path + suffix, "rb") as f:
                    raw += f.read()
        left = [t for t in (self.OPDS, self.CALENDAR, self.SHARE, *self.CROWD) if t.encode() in raw]
        assert left == []
        # The one-time compaction ran and cleared its flag.
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            assert (
                conn.execute(
                    text("SELECT 1 FROM app_settings WHERE key = 'db_compact_pending'")
                ).first()
                is None
            )
        engine.dispose()

    def test_compaction_failure_is_logged_not_fatal(self, monkeypatch, caplog):
        from sqlalchemy.engine import Connection
        from sqlalchemy.exc import OperationalError

        path = self._db_with_plaintext_tokens()
        real = Connection.exec_driver_sql

        def locked(self, statement, *args, **kwargs):
            if statement == "VACUUM":
                raise OperationalError("VACUUM", {}, Exception("database is locked"))
            return real(self, statement, *args, **kwargs)

        monkeypatch.setattr(Connection, "exec_driver_sql", locked)
        with caplog.at_level("WARNING", logger="grimoire"):
            init_db(path)
        assert any("compaction postponed" in r.message for r in caplog.records)
        flag = "SELECT 1 FROM app_settings WHERE key = 'db_compact_pending'"
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            assert conn.execute(text(flag)).first()
        engine.dispose()

        # The next start, with nothing in the way, compacts and clears it.
        monkeypatch.setattr(Connection, "exec_driver_sql", real)
        init_db(path)
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            assert conn.execute(text(flag)).first() is None
        engine.dispose()

    def test_rerunning_is_a_no_op(self):
        path = self._db_with_plaintext_tokens()
        init_db(path)
        before = self._one(path, "SELECT opds_token_hash, opds_token_sealed FROM users WHERE id='u1'")
        init_db(path)
        after = self._one(path, "SELECT opds_token_hash, opds_token_sealed FROM users WHERE id='u1'")
        assert before == after

    def test_downgrade_restores_the_plaintext_tokens(self):
        path = self._db_with_plaintext_tokens()
        init_db(path)
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), "9c4d2e7a1f30")
        engine.dispose()
        assert self._one(
            path, "SELECT opds_token, calendar_token FROM users WHERE id = 'u1'"
        ) == (self.OPDS, self.CALENDAR)
        assert self._one(path, "SELECT token FROM share_links WHERE id = 'l1'") == (self.SHARE,)


class TestOidcClientSecretAtRest:
    """0048 seals a plaintext OIDC client secret in app_settings."""

    SECRET = "plaintext-oidc-client-secret-value"

    def _db_with_plaintext_secret(self, value=SECRET):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), "5e1b8c3a7d42")
        with engine.begin() as conn:
            conn.execute(
                text("INSERT OR REPLACE INTO app_settings (key, value) VALUES (:k, :v)"),
                {"k": "oidc_client_secret", "v": value},
            )
            conn.execute(text("DELETE FROM app_settings WHERE key = 'db_compact_pending'"))
        engine.dispose()
        return path

    def _stored(self, path):
        engine = create_engine(f"sqlite:///{path}")
        try:
            with engine.connect() as conn:
                return conn.execute(
                    text("SELECT value FROM app_settings WHERE key = 'oidc_client_secret'")
                ).scalar()
        finally:
            engine.dispose()

    def test_plaintext_secret_is_sealed(self):
        from backend import token_vault
        from backend.services.app_settings import oidc_effective_client_secret

        path = self._db_with_plaintext_secret()
        init_db(path)
        stored = self._stored(path)
        assert stored != self.SECRET
        assert token_vault.unseal_secret(stored) == self.SECRET
        assert oidc_effective_client_secret({"oidc_client_secret": stored}) == self.SECRET
        assert _stamped_revision(path) == _alembic_head(path)

    def test_no_plaintext_left_in_the_file(self):
        path = self._db_with_plaintext_secret()
        init_db(path)  # converts, then compacts on the same startup
        with open(path, "rb") as fh:
            assert self.SECRET.encode() not in fh.read()

    def test_empty_secret_is_left_alone(self):
        path = self._db_with_plaintext_secret("")
        init_db(path)
        assert self._stored(path) == ""

    def test_downgrade_restores_plaintext(self):
        path = self._db_with_plaintext_secret()
        init_db(path)
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), "5e1b8c3a7d42")
        engine.dispose()
        assert self._stored(path) == self.SECRET


class TestExplicitLocked:
    """0049 locks every existing "no explicit content", the reading that cannot
    widen anyone's access."""

    def test_existing_off_is_locked_and_on_is_not(self):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), "7a2f9d4c1e85")
        with engine.begin() as conn:
            for uid, allowed in (("off", 0), ("on", 1), ("unset", None)):
                conn.execute(
                    text(
                        "INSERT INTO users (id, username, role, created_at, allow_explicit) "
                        "VALUES (:id, :id, 'player', '2026-01-01 00:00:00', :a)"
                    ),
                    {"id": uid, "a": allowed},
                )
        engine.dispose()
        init_db(path)
        engine = create_engine(f"sqlite:///{path}")
        try:
            with engine.connect() as conn:
                rows = dict(conn.execute(text("SELECT id, explicit_locked FROM users")).all())
        finally:
            engine.dispose()
        assert rows["off"] == 1
        assert rows["on"] == 0 and rows["unset"] == 0
        assert _stamped_revision(path) == _alembic_head(path)


class TestUserLastActivity:
    """0054 fills last_login_at/last_active_at from the sessions already there."""

    def test_backfilled_from_sessions(self):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), "7c2f9e4a1b58")
        with engine.begin() as conn:
            for uid in ("seen", "never"):
                conn.execute(
                    text(
                        "INSERT INTO users (id, username, role, created_at) "
                        "VALUES (:id, :id, 'player', '2026-01-01 00:00:00')"
                    ),
                    {"id": uid},
                )
            sessions = (
                ("s1", "2026-03-01 10:00:00", "2026-03-05 09:00:00"),
                ("s2", "2026-04-01 10:00:00", None),
            )
            for sid, created, used in sessions:
                conn.execute(
                    text(
                        "INSERT INTO auth_sessions (id, user_id, refresh_token_hash, "
                        "created_at, last_used_at, expires_at) "
                        "VALUES (:id, 'seen', :id, :c, :u, '2027-01-01 00:00:00')"
                    ),
                    {"id": sid, "c": created, "u": used},
                )
        engine.dispose()
        init_db(path)
        engine = create_engine(f"sqlite:///{path}")
        try:
            with engine.connect() as conn:
                rows = {
                    r[0]: (r[1], r[2])
                    for r in conn.execute(
                        text("SELECT id, last_login_at, last_active_at FROM users")
                    ).all()
                }
        finally:
            engine.dispose()
        # Newest session opened 1 April; the latest activity is that same
        # session's open, since its last_used_at was never set.
        assert rows["seen"][0].startswith("2026-04-01 10:00:00")
        assert rows["seen"][1].startswith("2026-04-01 10:00:00")
        assert rows["never"] == (None, None)
        assert _stamped_revision(path) == _alembic_head(path)


class TestSchemaAlignment:
    """0055 brings the migrated schema in line with the models, and ``alembic
    check`` keeps it there."""

    _BEFORE = "243b40052a01"
    _VARIANT_TABLES = ("books", "generic_maps", "tokens", "audio")

    def _db_at_0054(self):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), self._BEFORE)
        engine.dispose()
        return path

    def _seed(self, path, statements):
        engine = create_engine(f"sqlite:///{path}")
        try:
            with engine.begin() as conn:
                for sql in statements:
                    conn.execute(text(sql))
        finally:
            engine.dispose()

    def _rows(self, path, sql):
        engine = create_engine(f"sqlite:///{path}")
        try:
            with engine.connect() as conn:
                return conn.execute(text(sql)).all()
        finally:
            engine.dispose()

    def _check(self, path):
        """``alembic check`` against the database at ``path``: raises on drift."""
        engine = create_engine(f"sqlite:///{path}")
        try:
            with engine.connect() as conn:
                command.check(_alembic_config(conn))
        finally:
            engine.dispose()

    def _fks(self, path, table):
        engine = create_engine(f"sqlite:///{path}")
        try:
            return inspect(engine).get_foreign_keys(table)
        finally:
            engine.dispose()

    def _seed_0054(self, path):
        """Rows the 0054 schema allowed and the new keys and constraints don't."""
        users = [
            f"INSERT INTO users (id, username, role, created_at) "
            f"VALUES ('{uid}', '{uid}', 'player', '2026-01-01 00:00:00')"
            for uid in ("u1", "u2")
        ]
        self._seed(
            path,
            users
            + [
                "INSERT INTO campaigns (id, name, owner_id, is_gm_campaign) "
                "VALUES ('c1', 'Live', 'u1', 1)",
            ]
            + [
                "INSERT INTO characters (id, user_id, schema_ref, name, campaign_id, "
                f"gm_can_edit, status) VALUES ('{cid}', 'u1', 's', '{cid}', {campaign}, 1, "
                "'active')"
                for cid, campaign in (("live", "'c1'"), ("orphan", "'gone'"), ("solo", "NULL"))
            ]
            + [
                "INSERT INTO rulesets (id, campaign_id, owner_id, created_by_id, schema_id, "
                f"name) VALUES ('{rid}', {campaign}, {owner}, {author}, 's', '{rid}')"
                for rid, campaign, owner, author in (
                    ("personal", "NULL", "'u1'", "'u1'"),
                    ("abandoned", "NULL", "'ghost'", "'ghost'"),
                    ("table", "'c1'", "NULL", "'ghost'"),
                    ("server", "NULL", "NULL", "'u2'"),
                )
            ]
            + [
                "INSERT INTO ruleset_entries (id, ruleset_id, schema_id, content_type, "
                f"entry_id, name) VALUES ('e-{rid}', '{rid}', 's', 'feat', 'lucky', 'Lucky')"
                for rid in ("personal", "abandoned", "table", "server")
            ]
            + [
                "INSERT INTO share_links (id, token_hash, token_sealed, user_id, "
                f"resource_type, resource_id, filename) VALUES ('{lid}', {h}, {sealed}, 'u1', "
                "'book', 'b1', 'b.pdf')"
                for lid, h, sealed in (
                    ("good", "'hash-good'", "'sealed'"),
                    ("no-hash", "NULL", "'sealed'"),
                    ("no-seal", "'hash-ns'", "NULL"),
                )
            ],
        )

    def test_fresh_db_passes_alembic_check(self):
        """The migrations build exactly what the models declare. Fails when a
        model changes without a migration, or a migration without its model."""
        self._check(_fresh_db())

    def test_upgrade_from_0054_fixes_existing_rows(self):
        path = self._db_at_0054()
        self._seed_0054(path)
        init_db(path)
        assert _stamped_revision(path) == _alembic_head(path)
        self._check(path)

        characters = {
            r[0]: (r[1], r[2])
            for r in self._rows(path, "SELECT id, campaign_id, gm_can_edit FROM characters")
        }
        assert characters == {"live": ("c1", 1), "orphan": (None, 0), "solo": (None, 1)}

        rulesets = {
            r[0]: (r[1], r[2])
            for r in self._rows(path, "SELECT id, owner_id, created_by_id FROM rulesets")
        }
        # The ownerless personal ruleset is gone; a departed author is cleared.
        assert rulesets == {
            "personal": ("u1", "u1"),
            "table": (None, None),
            "server": (None, "u2"),
        }
        # Rebuilding rulesets kept every surviving ruleset's entries.
        entries = {r[0] for r in self._rows(path, "SELECT ruleset_id FROM ruleset_entries")}
        assert entries == {"personal", "table", "server"}

        assert [r[0] for r in self._rows(path, "SELECT id FROM share_links")] == ["good"]

        engine = create_engine(f"sqlite:///{path}")
        try:
            insp = inspect(engine)
            for table in self._VARIANT_TABLES:
                names = {i["name"] for i in insp.get_indexes(table)}
                assert f"ix_{table}_variant_parent_id" in names
                assert f"ix_{table}_variant_parent" not in names
            assert not {
                c["name"] for c in insp.get_columns("share_links") if c["nullable"]
            } & {"token_hash", "token_sealed"}
        finally:
            engine.dispose()
        assert not self._rows(path, "SELECT name FROM sqlite_master WHERE name LIKE '_alembic%'")

    def test_the_new_keys_hold(self):
        path = self._db_at_0054()
        self._seed_0054(path)
        engine, _ = init_db(path)
        try:
            with engine.begin() as conn:
                conn.execute(text("DELETE FROM campaigns WHERE id = 'c1'"))
            with engine.connect() as conn:
                live = conn.execute(
                    text("SELECT campaign_id FROM characters WHERE id = 'live'")
                ).scalar()
                assert live is None
            # A personal ruleset now needs its owner to exist.
            with engine.connect() as conn:
                try:
                    conn.execute(
                        text(
                            "INSERT INTO rulesets (id, owner_id, schema_id, name) "
                            "VALUES ('x', 'nobody', 's', 'x')"
                        )
                    )
                    conn.commit()
                    raised = False
                except Exception:
                    conn.rollback()
                    raised = True
            assert raised
        finally:
            engine.dispose()
        ondelete = {
            fk["constrained_columns"][0]: fk["options"].get("ondelete")
            for fk in self._fks(path, "characters")
        }
        assert ondelete["campaign_id"] == "SET NULL"

    def test_downgrade_restores_the_0054_schema(self):
        path = self._db_at_0054()
        assert not [
            fk for fk in self._fks(path, "characters") if fk["referred_table"] == "campaigns"
        ]
        assert not [
            fk for fk in self._fks(path, "rulesets") if fk["constrained_columns"] == ["owner_id"]
        ]
        engine = create_engine(f"sqlite:///{path}")
        try:
            insp = inspect(engine)
            assert {
                c["name"] for c in insp.get_columns("share_links") if c["nullable"]
            } >= {"token_hash", "token_sealed"}
            for table in self._VARIANT_TABLES:
                assert f"ix_{table}_variant_parent" in {
                    i["name"] for i in insp.get_indexes(table)
                }
        finally:
            engine.dispose()

    def test_downgrade_keeps_ruleset_entries(self):
        path = _fresh_db()
        self._seed(
            path,
            [
                "INSERT INTO users (id, username, role, created_at) "
                "VALUES ('u1', 'u1', 'player', '2026-01-01 00:00:00')",
                "INSERT INTO rulesets (id, owner_id, schema_id, name) "
                "VALUES ('r1', 'u1', 's', 'Mine')",
                "INSERT INTO ruleset_entries (id, ruleset_id, schema_id, content_type, "
                "entry_id, name) VALUES ('e1', 'r1', 's', 'feat', 'lucky', 'Lucky')",
            ],
        )
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), self._BEFORE)
        engine.dispose()
        assert self._rows(path, "SELECT id FROM ruleset_entries") == [("e1",)]

    def test_rerunning_is_a_no_op(self):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            # Replays 0055 over a schema that already has its changes.
            command.stamp(_alembic_config(conn), self._BEFORE)
        engine.dispose()
        init_db(path)
        assert _stamped_revision(path) == _alembic_head(path)
        assert len(
            [fk for fk in self._fks(path, "characters") if fk["referred_table"] == "campaigns"]
        ) == 1
        self._check(path)


class TestBookTextPagesMigration:
    """0056 backfills books.text_pages from the search index in one pass."""

    def test_backfills_books_indexed_from_their_own_text(self):
        path = os.path.join(tempfile.mkdtemp(), "text_pages.db")
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), "2369ce04d145")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE VIRTUAL TABLE book_search USING fts5("
                    "book_id UNINDEXED, page_number UNINDEXED, content)"
                )
            )
            books = [
                # id, indexed, index_error, mime, search rows
                ("native", 1, "", "application/pdf", 3),
                ("empty", 1, "", "application/pdf", 0),
                ("ocrd", 1, "ocr", "application/pdf", 5),
                ("pending", 0, "", "application/pdf", 0),
                ("epub", 1, "", "application/epub+zip", 2),
            ]
            for book_id, indexed, error, mime, rows in books:
                conn.execute(
                    text(
                        "INSERT INTO books (id, title, filename, filepath, relative_path, "
                        "indexed, index_error, mime_type) "
                        "VALUES (:id, :id, :id, :id, :id, :indexed, :error, :mime)"
                    ),
                    {"id": book_id, "indexed": indexed, "error": error, "mime": mime},
                )
                for page in range(1, rows + 1):
                    conn.execute(
                        text("INSERT INTO book_search VALUES (:id, :p, 'words')"),
                        {"id": book_id, "p": page},
                    )
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), "head")
        with engine.connect() as conn:
            got = dict(conn.execute(text("SELECT id, text_pages FROM books")).fetchall())
        assert got == {"native": 3, "empty": 0, "ocrd": None, "pending": None, "epub": None}

    def test_a_db_without_a_search_index_just_gains_the_column(self):
        path = os.path.join(tempfile.mkdtemp(), "no_fts.db")
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), "2369ce04d145")
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), "head")
        columns = {c["name"] for c in inspect(engine).get_columns("books")}
        assert "text_pages" in columns
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), "2369ce04d145")
        columns = {c["name"] for c in inspect(create_engine(f"sqlite:///{path}")).get_columns("books")}
        assert "text_pages" not in columns


class TestGuestCodesAtRest:
    """0057 hashes and seals guest invite codes and drops guest_invites_enabled."""

    CODE = "LEGACYCODE"

    def _db_with_plaintext_code(self):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), "5d1e8a3c7b20")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO users (id, username, role, created_at, is_guest) "
                    "VALUES ('g1', 'guest_1', 'guest', '2026-01-01 00:00:00', 1)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO campaigns (id, name, owner_id, guest_invites_enabled) "
                    "VALUES ('c1', 'Camp', 'g1', 1)"
                )
            )
            conn.execute(
                text(
                    "INSERT INTO campaign_members (id, campaign_id, user_id, status, is_guest, "
                    "guest_code) VALUES ('m1', 'c1', 'g1', 'accepted', 1, :c)"
                ),
                {"c": self.CODE},
            )
        engine.dispose()
        return path

    def _columns(self, path, table):
        engine = create_engine(f"sqlite:///{path}")
        try:
            return {c["name"] for c in inspect(engine).get_columns(table)}
        finally:
            engine.dispose()

    def test_an_existing_code_keeps_working_by_its_hash(self):
        from backend import token_vault

        path = self._db_with_plaintext_code()
        init_db(path)
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            code_hash, sealed = conn.execute(
                text("SELECT guest_code_hash, guest_code_sealed FROM campaign_members")
            ).one()
        engine.dispose()
        assert code_hash == token_vault.lookup_hash(self.CODE)
        assert token_vault.unseal(sealed) == self.CODE
        assert "guest_code" not in self._columns(path, "campaign_members")
        assert "guest_invites_enabled" not in self._columns(path, "campaigns")
        assert _stamped_revision(path) == _alembic_head(path)

    def test_no_plaintext_code_survives_in_the_file(self):
        path = self._db_with_plaintext_code()
        init_db(path)
        create_engine(f"sqlite:///{path}").dispose()
        raw = b""
        for suffix in ("", "-wal", "-journal"):
            if os.path.exists(path + suffix):
                with open(path + suffix, "rb") as f:
                    raw += f.read()
        assert self.CODE.encode() not in raw

    def test_downgrade_restores_the_plaintext_code(self):
        path = self._db_with_plaintext_code()
        init_db(path)
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), "5d1e8a3c7b20")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT guest_code FROM campaign_members")).scalar() == (
                self.CODE
            )
            assert conn.execute(text("SELECT guest_invites_enabled FROM campaigns")).scalar() == 1
        engine.dispose()
        assert "guest_code_hash" not in self._columns(path, "campaign_members")

    def test_rerunning_is_a_no_op(self):
        path = self._db_with_plaintext_code()
        init_db(path)
        init_db(path)
        assert "guest_code_hash" in self._columns(path, "campaign_members")


class TestBookCoverImage:
    """0058 adds books.cover_image, a custom cover's filename, defaulting to ""."""

    def test_upgrade_adds_the_column_and_downgrade_drops_it(self):
        path = os.path.join(tempfile.mkdtemp(), "book_cover.db")
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), "e50b2a525948")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO books (id, title, filename, filepath, relative_path) "
                    "VALUES ('b1', 'Book', 'b.pdf', '/lib/b.pdf', 'b.pdf')"
                )
            )
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), "head")
        with engine.connect() as conn:
            # An existing row reads as "no custom cover".
            assert conn.execute(text("SELECT cover_image FROM books")).scalar() == ""
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), "e50b2a525948")
        engine.dispose()
        engine = create_engine(f"sqlite:///{path}")
        columns = {c["name"] for c in inspect(engine).get_columns("books")}
        engine.dispose()
        assert "cover_image" not in columns

    def test_rerunning_is_a_no_op(self):
        path = _fresh_db()
        init_db(path)
        engine = create_engine(f"sqlite:///{path}")
        columns = {c["name"] for c in inspect(engine).get_columns("books")}
        engine.dispose()
        assert "cover_image" in columns
        assert _stamped_revision(path) == _alembic_head(path)



class TestArmoryGameTypes:
    """0062 adds game_type, makes system names unique per game type, and adds factions."""

    _BEFORE = "4d7e1c9b2a63"

    def _db_at_0061(self):
        path = os.path.join(tempfile.mkdtemp(), "armory.db")
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), self._BEFORE)
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO game_systems (id, name, slug) VALUES ('s1', 'BattleTech', 'bt')")
            )
            conn.execute(
                text(
                    "INSERT INTO books (id, game_system_id, title, filename, filepath, "
                    "relative_path) VALUES ('b1', 's1', 'TW', 'tw.pdf', '/l/tw.pdf', 'tw.pdf')"
                )
            )
        engine.dispose()
        return path

    def _uniques(self, path):
        engine = create_engine(f"sqlite:///{path}")
        try:
            return {
                tuple(u["column_names"]) for u in inspect(engine).get_unique_constraints(
                    "game_systems"
                )
            }
        finally:
            engine.dispose()

    def test_upgrade_keeps_systems_and_their_books(self):
        path = self._db_at_0061()
        # init_db runs the upgrade the way the app does: foreign keys on, so the
        # rebuild of game_systems only works with them switched off around it.
        init_db(path)
        assert _stamped_revision(path) == _alembic_head(path)
        engine = create_engine(f"sqlite:///{path}")
        try:
            with engine.begin() as conn:
                assert conn.execute(text("SELECT game_type FROM game_systems")).scalar() == "ttrpg"
                assert conn.execute(
                    text("SELECT game_system_id, game_type FROM books")
                ).one() == ("s1", "ttrpg")
                # The wargame of the same name and slug now fits beside it...
                conn.execute(
                    text(
                        "INSERT INTO game_systems (id, name, slug, game_type) "
                        "VALUES ('s2', 'BattleTech', 'bt', 'wargame')"
                    )
                )
                tables = set(inspect(conn).get_table_names())
            assert {"factions", "book_factions"} <= tables
        finally:
            engine.dispose()
        uniques = self._uniques(path)
        assert ("game_type", "name") in uniques and ("game_type", "slug") in uniques
        assert ("name",) not in uniques

    def test_downgrade_renames_wargames_apart(self):
        path = self._db_at_0061()
        init_db(path)
        engine = create_engine(f"sqlite:///{path}")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO game_systems (id, name, slug, game_type) "
                    "VALUES ('s2', 'BattleTech', 'bt', 'wargame')"
                )
            )
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), self._BEFORE)
        with engine.connect() as conn:
            rows = dict(conn.execute(text("SELECT id, slug FROM game_systems")).all())
            assert rows == {"s1": "bt", "s2": "armory--bt"}
            assert conn.execute(text("SELECT COUNT(*) FROM books")).scalar() == 1
            assert "factions" not in set(inspect(conn).get_table_names())
        engine.dispose()
        assert ("name",) in self._uniques(path)

    def test_rerunning_is_a_no_op(self):
        path = _fresh_db()
        init_db(path)
        assert _stamped_revision(path) == _alembic_head(path)
        assert ("game_type", "slug") in self._uniques(path)

    def test_rows_left_dangling_are_logged_not_deleted(self, caplog):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        try:
            with engine.connect() as conn:
                # Keys are off on this plain engine, as they are while migrating.
                conn.execute(
                    text(
                        "INSERT INTO books (id, game_system_id, title, filename, filepath, "
                        "relative_path) VALUES ('b9', 'gone', 'T', 't.pdf', '/l/t9.pdf', 't.pdf')"
                    )
                )
                conn.commit()
                with caplog.at_level("WARNING", logger="grimoire"):
                    _warn_foreign_key_violations(conn)
                assert conn.execute(text("SELECT COUNT(*) FROM books")).scalar() == 1
        finally:
            engine.dispose()
        assert "reference missing parents after migrating (books)" in caplog.text


class TestArmiesAndLeagues:
    """0063 adds the army builder's and leagues' tables, and nothing else."""

    _BEFORE = "8b2f5d1e7c40"
    _TABLES = {"armies", "publication_links", "leagues", "league_members", "league_games"}

    def _tables(self, path):
        engine = create_engine(f"sqlite:///{path}")
        try:
            return set(inspect(engine).get_table_names())
        finally:
            engine.dispose()

    def test_upgrade_from_0062_creates_the_tables(self):
        path = os.path.join(tempfile.mkdtemp(), "armies.db")
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), self._BEFORE)
        engine.dispose()
        assert not self._TABLES & self._tables(path)
        init_db(path)
        assert _stamped_revision(path) == _alembic_head(path)
        assert self._TABLES <= self._tables(path)

    def test_upgrade_is_idempotent_and_downgrade_drops_them(self):
        path = _fresh_db()
        engine = create_engine(f"sqlite:///{path}")
        # Back to 0062 with the tables still there, as after a partial apply:
        # the upgrade must step over what already exists.
        with engine.begin() as conn:
            conn.execute(text("UPDATE alembic_version SET version_num = :v"), {"v": self._BEFORE})
        engine.dispose()
        init_db(path)
        assert _stamped_revision(path) == _alembic_head(path)
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), self._BEFORE)
        engine.dispose()
        assert not self._TABLES & self._tables(path)

    def test_upgrade_renames_the_earlier_builds_owner_column(self):
        """The earlier wargame build made ``armies`` with ``owner_id``: keep its rows."""
        path = os.path.join(tempfile.mkdtemp(), "legacy.db")
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), self._BEFORE)
        with engine.begin() as conn:
            conn.execute(
                text(
                    "CREATE TABLE armies (id VARCHAR(36) PRIMARY KEY, "
                    "owner_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE, "
                    "name VARCHAR(255) NOT NULL, game_system_id VARCHAR(36), "
                    "faction_id VARCHAR(36), system_name VARCHAR(255), points INTEGER, "
                    "points_limit INTEGER, cost_name VARCHAR(40), source VARCHAR(20), "
                    "source_filename VARCHAR(255), data JSON, progress JSON, notes TEXT, "
                    "created_at DATETIME, updated_at DATETIME)"
                )
            )
            conn.execute(text("CREATE INDEX ix_armies_owner_id ON armies (owner_id)"))
            conn.execute(text("INSERT INTO armies (id, owner_id, name) VALUES ('a1', 'u1', 'Host')"))
        engine.dispose()
        init_db(path)
        assert _stamped_revision(path) == _alembic_head(path)
        engine = create_engine(f"sqlite:///{path}")
        try:
            insp = inspect(engine)
            columns = {c["name"] for c in insp.get_columns("armies")}
            assert "user_id" in columns and "owner_id" not in columns
            indexes = {i["name"] for i in insp.get_indexes("armies")}
            assert "ix_armies_user_id" in indexes and "ix_armies_owner_id" not in indexes
            with engine.connect() as conn:
                row = conn.execute(text("SELECT user_id, name FROM armies")).one()
            assert tuple(row) == ("u1", "Host")
        finally:
            engine.dispose()


class TestMigrationLock:
    """Only one process migrates at a time, even where the data mount ignores flock()."""

    def test_locks_beside_the_database_and_in_the_temp_directory(self, tmp_path):
        from backend.file_locks import held_elsewhere, local_twin
        from backend.models import db as db_module

        db_path = str(tmp_path / "grimoire.db")
        sidecar = f"{db_path}.migrate.lock"
        with db_module._migration_lock(db_path):
            assert held_elsewhere(sidecar)
            assert os.path.exists(local_twin(sidecar))
        assert not held_elsewhere(sidecar)

    def test_no_usable_lock_file_still_migrates(self, tmp_path):
        from unittest.mock import patch

        from backend.models import db as db_module

        with patch.object(db_module.FileLock, "acquire", side_effect=PermissionError("ro")):
            with db_module._migration_lock(str(tmp_path / "grimoire.db")):
                pass

    def test_in_memory_databases_take_no_lock(self):
        from backend.models import db as db_module

        with db_module._migration_lock(":memory:"):
            pass
        with db_module._migration_lock(""):
            pass

    def test_two_processes_create_a_new_database_together(self, tmp_path):
        """Both workers come up on a fresh database: one migrates, the other waits."""
        import multiprocessing

        db_path = str(tmp_path / "grimoire.db")
        ctx = multiprocessing.get_context("spawn")
        procs = [ctx.Process(target=_init_db_in_child, args=(db_path,)) for _ in range(2)]
        for proc in procs:
            proc.start()
        for proc in procs:
            proc.join(120)
        assert [proc.exitcode for proc in procs] == [0, 0]
        engine = create_engine(f"sqlite:///{db_path}")
        assert "app_settings" in inspect(engine).get_table_names()
        engine.dispose()


def _init_db_in_child(db_path: str) -> None:
    from backend.models.db import init_db

    engine, _ = init_db(db_path)
    engine.dispose()


class TestUnqueueNonPdfOcrMigration:
    """0072 takes image-only EPUBs and DjVus off the OCR queue, which reads PDFs only."""

    def test_non_pdf_books_stuck_on_the_queue_are_marked_image_only(self):
        path = os.path.join(tempfile.mkdtemp(), "unqueue.db")
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), "5c1e8a7d3f90")
        with engine.begin() as conn:
            books = [
                # id, mime, ocr_pending, indexed
                ("epub", "application/epub+zip", 1, 0),
                ("djvu", "image/vnd.djvu", 1, 0),
                ("pdf", "application/pdf", 1, 0),
                ("done", "application/epub+zip", 0, 1),
            ]
            for book_id, mime, pending, indexed in books:
                conn.execute(
                    text(
                        "INSERT INTO books (id, title, filename, filepath, relative_path, "
                        "mime_type, ocr_pending, indexed, index_failed, index_error) "
                        "VALUES (:id, :id, :id, :id, :id, :mime, :pending, :indexed, 0, '')"
                    ),
                    {"id": book_id, "mime": mime, "pending": pending, "indexed": indexed},
                )
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), "head")
        with engine.connect() as conn:
            got = {
                row[0]: tuple(row[1:])
                for row in conn.execute(
                    text("SELECT id, ocr_pending, indexed, index_error FROM books")
                ).fetchall()
            }
        engine.dispose()
        assert got == {
            "epub": (0, 1, "image-only"),
            "djvu": (0, 1, "image-only"),
            # A queued PDF is the OCR queue's to finish.
            "pdf": (1, 0, ""),
            "done": (0, 1, ""),
        }


class TestMcpOAuthMigration:
    """0074 adds the OAuth tables and grant columns (issue #906) without touching keys."""

    def _db_with_a_key(self):
        path = os.path.join(tempfile.mkdtemp(), "oauth.db")
        engine = create_engine(f"sqlite:///{path}")
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), "9b4e2f7a1c63")
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO users (id, username, role) VALUES ('u1','u','admin')"))
            conn.execute(
                text(
                    "INSERT INTO api_keys (id, user_id, name, prefix, key_hash, permissions) "
                    "VALUES ('k1', 'u1', 'key', 'grim_abc', :h, '{}')"
                ),
                {"h": "a" * 64},
            )
        return path, engine

    def test_existing_keys_are_untouched_and_are_not_grants(self):
        path, engine = self._db_with_a_key()
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), "head")
        insp = inspect(engine)
        assert insp.has_table("oauth_clients") and insp.has_table("oauth_codes")
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT key_hash, client_id, access_token_hash FROM api_keys")
            ).one()
        engine.dispose()
        assert row == ("a" * 64, None, None)

    def test_downgrade_drops_grants_but_keeps_keys(self):
        path, engine = self._db_with_a_key()
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), "head")
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO api_keys (id, user_id, name, prefix, key_hash, client_id) "
                    "VALUES ('g1', 'u1', 'Claude', 'oauth', :h, 'client-1')"
                ),
                {"h": "b" * 64},
            )
        with engine.connect() as conn:
            command.downgrade(_alembic_config(conn), "9b4e2f7a1c63")
        insp = inspect(engine)
        assert not insp.has_table("oauth_clients") and not insp.has_table("oauth_codes")
        assert "client_id" not in {c["name"] for c in insp.get_columns("api_keys")}
        with engine.connect() as conn:
            ids = [r[0] for r in conn.execute(text("SELECT id FROM api_keys")).fetchall()]
        # Upgrading again is clean: the migration is idempotent.
        with engine.connect() as conn:
            command.upgrade(_alembic_config(conn), "head")
        engine.dispose()
        assert ids == ["k1"]


def test_the_migrations_have_one_head():
    """Startup runs ``upgrade head``, which fails when two revisions both end the chain.

    Two branches that each add a migration after the same parent leave two heads
    once both merge; the later one's ``down_revision`` has to name the other.
    """
    from alembic.script import ScriptDirectory

    engine = create_engine("sqlite://")
    with engine.connect() as conn:
        cfg = _alembic_config(conn)
    engine.dispose()
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
