# Data Model Reference

A map of Grimoire's database schema - the tables, their foreign-key relationships, and
the notable constraints. The schema is defined by the SQLAlchemy models in
[`backend/models/`](../backend/models/) (`library.py`, `media.py`, `users.py`,
`campaigns.py`, `settings.py`, `api_keys.py`, …); this document is a companion reference, so **keep it in
sync when you change a model**.

The backend runs on SQLite by default, or on PostgreSQL 15+ when `DATABASE_URL` is set (see
[PostgreSQL](postgresql.md) and [PostgreSQL differences](#postgresql-differences) below).
All primary keys are 36-char UUID strings (`_uuid()`) except `app_settings`, which is keyed
by its `key` string. Timestamps are UTC (`_utcnow()`), stored naive; PostgreSQL sessions run
in UTC so the two agree.

Columns are declared in SQLAlchemy 2.0's typed style, `name: Mapped[str] = mapped_column(...)`,
so mypy knows each attribute's Python type. The annotation also sets nullability when
`mapped_column` is not given `nullable=`: `Mapped[str]` means `NOT NULL` and
`Mapped[Optional[str]]` allows NULL. A column that can hold NULL in the database - including
one with a `default` but no `nullable=False` - is annotated `Optional[...]`, so code reading it
has to handle `None`. Relationships are annotated too (`Mapped[list["Book"]]`,
`Mapped[Optional["GameSystem"]]`).

## Entity-Relationship Diagram

The diagram groups tables by their model file. Solid lines are foreign keys; the crow's-foot
end marks the "many" side. Media tables (`generic_maps`, `tokens`, `audio`, `models_3d`) and the
`*_folders` tag tables have no foreign keys - their `variant_parent_id` self-link is a soft
reference, not a declared FK (see below) - and they are linked to campaigns only indirectly,
through `campaign_resources` (a polymorphic `resource_type` + `resource_id`, not a real FK),
so they are omitted from the relationship graph for clarity. `folder_naming_rules` and
`folder_access_rules` have no foreign keys either, and are left out for the same reason.

```mermaid
erDiagram
    users ||--o{ auth_sessions : "signed in from"
    users ||--o{ campaigns : owns
    users ||--o{ campaign_members : "member of"
    users ||--o{ bookmarks : has
    users ||--o{ favorites : has
    users ||--o{ saved_filters : has
    users ||--o{ pins : has
    users ||--o{ audio_sets : saves
    users ||--o{ user_themes : installs
    users ||--o{ character_schemas : installs
    users ||--o{ user_importers : installs
    users ||--o{ characters : owns
    campaigns ||--o{ characters : hosts
    content_packs ||--o{ content_entries : supplies
    campaigns ||--o{ rulesets : owns
    users ||--o{ rulesets : "owns (personal)"
    rulesets ||--o{ ruleset_entries : holds
    users ||--o{ user_access_grants : "granted access by"
    users ||--o{ session_availability : declares
    users ||--o{ player_session_notes : writes
    users ||--o{ wiki_pages : "created by"
    users ||--o{ wiki_page_shares : "shared with"
    users ||--o{ wiki_page_hidden : "hides"
    users ||--o{ wiki_templates : "created by"
    users ||--o{ campaign_resource_shares : "shared with"
    users ||--o{ campaign_files : "uploaded by"
    users ||--o{ api_keys : owns
    users ||--o{ connector_connections : "keys for"
    users ||--o{ connector_sends : sent
    users ||--o{ oauth_codes : approves
    oauth_clients ||--o{ oauth_codes : requests
    users ||--o{ share_links : creates
    users ||--o{ armies : owns
    users ||--o{ leagues : organises
    users ||--o{ league_members : "plays in"
    users ||--o{ league_games : plays
    users ||--o{ league_resource_shares : "shared with"

    game_systems ||--o{ books : contains
    books ||--o{ books : "has variant"
    game_systems ||--o{ campaigns : "system for"
    game_systems ||--o{ game_systems : "container of"
    game_systems ||--o{ factions : "armies of"
    factions ||--o{ factions : "sub-faction of"
    books ||--o{ book_factions : "filed under"
    factions ||--o{ book_factions : files
    books ||--o{ book_system_links : "also shown on"
    game_systems ||--o{ book_system_links : "shows linked"
    game_systems ||--o{ system_content_packs : "fills compendium from"
    game_systems ||--o{ system_character_sheets : "plays with"

    genres ||--o{ genres : "parent of"

    books ||--o{ bookmarks : "bookmarked in"

    campaigns ||--o{ campaign_members : has
    campaigns ||--o{ campaign_resources : links
    campaigns ||--o{ campaign_categories : groups
    campaigns ||--o{ campaign_files : stores
    campaigns ||--o{ session_notes : has
    campaigns ||--|| campaign_schedules : "scheduled by"
    campaigns ||--o{ session_availability : tracks
    campaigns ||--o{ game_sessions : "outings of"
    users |o--o{ game_sessions : "runs / proposed"
    game_sessions ||--o{ game_session_people : "signed up / came"
    users ||--o{ game_session_people : "plays in"
    game_sessions ||--o{ game_session_reports : "reported in"
    campaigns ||--o{ wiki_pages : contains
    campaigns ||--o{ wiki_templates : owns
    campaigns ||--o{ wiki_page_links : "scoped to"
    campaigns ||--o{ gm_screen_panels : "GM screens"
    users ||--o{ gm_screen_panels : "own board"
    campaigns ||--o{ campaigns : "parent of"

    campaign_resources ||--o{ campaign_resource_shares : "shared via"
    campaign_categories ||--o{ campaign_resources : categorizes
    campaign_categories ||--o{ wiki_pages : "categorizes (legacy)"

    session_notes ||--o{ player_session_notes : has
    session_notes ||--|| gm_session_notes : has

    wiki_pages ||--o{ wiki_page_shares : "shared via"
    wiki_pages ||--o{ wiki_page_hidden : "hidden via"
    wiki_pages ||--o{ wiki_pages : "parent of"
    wiki_pages ||--o{ wiki_page_links : "source of"
    wiki_pages ||--o{ wiki_page_links : "target of"
    wiki_pages ||--o{ wiki_map_pins : "pins on"
    wiki_pages |o--o{ wiki_map_pins : "pinned by"
    wiki_pages ||--o| wiki_map_fog : "hidden by"
    campaigns ||--o{ wiki_page_revisions : "page history"
    campaigns ||--o{ wiki_trashed_pages : "wiki trash"

    tags ||--o{ resource_tags : "applied via"

    game_systems ||--o{ armies : "army for"
    factions ||--o{ armies : "army of"
    books ||--o{ publication_links : "opened by"
    game_systems ||--o{ leagues : "played in"
    leagues ||--o{ league_members : has
    leagues ||--o{ league_games : records
    leagues ||--o{ league_resources : shares
    league_resources ||--o{ league_resource_shares : "private to"
    armies ||--o{ league_members : "registered as"
    armies ||--o{ league_games : "played with"
```

## Foreign keys

There are 34 `ForeignKey` declarations across the models, plus the three self-referential
keys (`campaigns.parent_campaign_id`, `wiki_pages.parent_id`, `genres.parent_id`) and the
polymorphic soft links from `campaign_resources`/`favorites`/`resource_tags`/
`user_access_grants`, which are *not* declared foreign keys.

`variant_parent_id` on `books`/`generic_maps`/`tokens`/`audio`/`models_3d` (issues #304, #306) is a
self-referential **soft** link, deliberately not declared as a `ForeignKey`. SQLite cannot
add a real one without a `batch_alter_table` rebuild of a heavily-indexed table, and with
`PRAGMA foreign_keys=ON` it would make deleting a game system fail — `GameSystem.books`
cascades to its books, and any book carrying variants would trip the constraint.
`game_systems.cover_book_id` is the existing precedent. The invariants an FK could not
express anyway (two levels only, no self-parenting, no cycles) are enforced in
`backend/services/variants.py`.

`game_systems.parent_id` - set on the child systems of a container folder (issues #261/#262) -
is a soft self-link for the same reason: adding a real key means rebuilding `game_systems`,
which `books` and `campaigns` reference, and migrations run with `PRAGMA foreign_keys=ON`. The
ORM relationship (`GameSystem.parent`/`children`) is declared with an explicit `primaryjoin`,
and the scanner keeps the link consistent: it re-points a container's children before dropping
a system, and refuses to prune a system that still has children.

The schema the migrations build matches these models exactly: `alembic check` on a freshly
migrated database reports nothing, and `TestSchemaAlignment` in
`backend/tests/test_db_migrations.py` runs that check in CI. A model change therefore needs
its migration in the same change (and the reverse).

| From (table.column) | To (table.column) | Notes |
| --- | --- | --- |
| `books.game_system_id` | `game_systems.id` | nullable; a book may be unassigned |
| `factions.game_system_id` | `game_systems.id` | `ON DELETE CASCADE`: a pruned system takes its factions |
| `factions.parent_id` | `factions.id` | self-referential; nullable; `ON DELETE CASCADE` |
| `book_factions.book_id` | `books.id` | `ON DELETE CASCADE` |
| `book_factions.faction_id` | `factions.id` | `ON DELETE CASCADE` |
| `book_system_links.book_id` | `books.id` | `ON DELETE CASCADE` |
| `book_system_links.game_system_id` | `game_systems.id` | `ON DELETE CASCADE`: a pruned system takes its links |
| `system_content_packs.game_system_id` | `game_systems.id` | `ON DELETE CASCADE`. `pack_id` is a soft link to `content_packs.pack_id` (not a FK) |
| `system_character_sheets.game_system_id` | `game_systems.id` | `ON DELETE CASCADE`. `schema_id` is a soft link to `character_schemas.schema_id` (not a FK) |
| `genres.parent_id` | `genres.id` | self-referential; nullable (tiered genres) |
| `bookmarks.user_id` | `users.id` | |
| `user_access_grants.user_id` | `users.id` | grants are deleted with the user, and never moved by a guest merge |
| `bookmarks.book_id` | `books.id` | |
| `favorites.user_id` | `users.id` | `item_id` is a soft link (not a FK) |
| `saved_filters.user_id` | `users.id` | per-user sort/filter presets |
| `pins.user_id` | `users.id` | per-user pinned folders and systems |
| `audio_sets.user_id` | `users.id` | per-user named playlists and soundboards |
| `user_themes.user_id` | `users.id` | per-user installed colour themes |
| `character_schemas.user_id` | `users.id` | per-user installed character sheet definitions; **nullable** - null is a server-wide sheet (migration 0076) |
| `user_importers.user_id` | `users.id` | character importers a user installed for themselves |
| `characters.user_id` | `users.id` | per-user characters |
| `characters.campaign_id` | `campaigns.id` | the table a character is played at; its owner and members may read the sheet. **ON DELETE SET NULL** (migration 0055): deleting the campaign hands the character back to its player, and also turns `gm_can_edit` off |
| `content_entries.pack_id` | `content_packs.id` | catalog entries, deleted with their pack |
| `rulesets.campaign_id` | `campaigns.id` | the table a ruleset belongs to; null for a personal or server-wide one |
| `rulesets.owner_id` | `users.id` | the one user a personal ruleset reaches; deleted with them (by `purge_user_data` - the key, added by migration 0055, has no `ON DELETE`) |
| `rulesets.created_by_id` | `users.id` | who added it, for display; cleared when they are deleted |
| `ruleset_entries.ruleset_id` | `rulesets.id` | entries, deleted with their ruleset |
| `auth_sessions.user_id` | `users.id` | one row per login session; deleted with the user |
| `api_keys.user_id` | `users.id` | the user the key acts as; keys are deleted with the user and never moved by a guest merge |
| `oauth_codes.client_id` | `oauth_clients.client_id` | the client that asked; deleted with the client |
| `oauth_codes.user_id` | `users.id` | the user who approved (null while pending); deleted with the user and never moved by a guest merge |
| `share_links.user_id` | `users.id` | the link's creator, whose permissions it serves with; links are deleted with the user and never moved by a guest merge |
| `connector_connections.user_id` | `users.id` | the user whose key it is; deleted with the user and never moved by a guest merge |
| `connector_sends.user_id` | `users.id` | who sent the item; deleted with the user and never moved by a guest merge |
| `campaigns.owner_id` | `users.id` | the GM who created it, or whom it was handed to |
| `campaigns.parent_campaign_id` | `campaigns.id` | self-referential; nullable |
| `campaigns.system_id` | `game_systems.id` | nullable; falls back to `system_name` |
| `campaign_members.campaign_id` | `campaigns.id` | |
| `campaign_members.user_id` | `users.id` | |
| `campaign_resources.campaign_id` | `campaigns.id` | |
| `campaign_resources.category_id` | `campaign_categories.id` | nullable |
| `campaign_resource_shares.resource_id` | `campaign_resources.id` | |
| `campaign_resource_shares.user_id` | `users.id` | |
| `campaign_categories.campaign_id` | `campaigns.id` | |
| `campaign_files.campaign_id` | `campaigns.id` | |
| `campaign_files.uploaded_by_id` | `users.id` | nullable |
| `campaign_schedules.campaign_id` | `campaigns.id` | one-to-one (`unique`) |
| `session_notes.campaign_id` | `campaigns.id` | |
| `session_availability.campaign_id` | `campaigns.id` | |
| `session_availability.user_id` | `users.id` | |
| `game_sessions.campaign_id` | `campaigns.id` | `ON DELETE CASCADE`: a deleted campaign takes its sessions |
| `game_sessions.gm_id` | `users.id` | nullable; cleared when the user is deleted |
| `game_sessions.created_by_id` | `users.id` | nullable; attribution, cleared when the user is deleted |
| `game_session_people.game_session_id` | `game_sessions.id` | `ON DELETE CASCADE` |
| `game_session_people.user_id` | `users.id` | deleted with them |
| `game_session_reports.game_session_id` | `game_sessions.id` | `ON DELETE CASCADE`; the page stays |
| `player_session_notes.session_id` | `session_notes.id` | |
| `player_session_notes.user_id` | `users.id` | |
| `gm_session_notes.session_id` | `session_notes.id` | one-to-one (`unique`) |
| `wiki_pages.campaign_id` | `campaigns.id` | |
| `wiki_pages.created_by_id` | `users.id` | nullable |
| `wiki_pages.parent_id` | `wiki_pages.id` | self-referential; nesting |
| `wiki_pages.category_id` | `campaign_categories.id` | legacy; nullable |
| `wiki_templates.campaign_id` | `campaigns.id` | per-campaign copies |
| `wiki_templates.created_by_id` | `users.id` | nullable |
| `wiki_page_shares.page_id` | `wiki_pages.id` | |
| `wiki_page_shares.user_id` | `users.id` | |
| `wiki_page_hidden.page_id` | `wiki_pages.id` | |
| `wiki_page_hidden.user_id` | `users.id` | |
| `wiki_page_links.campaign_id` | `campaigns.id` | |
| `gm_screen_panels.campaign_id` | `campaigns.id` | `ON DELETE CASCADE`: a deleted campaign takes its GM screens |
| `gm_screen_panels.user_id` | `users.id` | whose board it is on; deleted with them (by `purge_user_data` - no `ON DELETE`) |
| `wiki_page_links.source_page_id` | `wiki_pages.id` | |
| `wiki_page_links.target_page_id` | `wiki_pages.id` | |
| `wiki_map_pins.page_id` | `wiki_pages.id` | `ON DELETE CASCADE`: a map page takes its pins |
| `wiki_map_pins.target_page_id` | `wiki_pages.id` | nullable; `ON DELETE SET NULL`. The app settles these pins before it deletes a page: a pin to a public page is left unlinked, one to a restricted page is made GM-only or deleted, so it is never shown to someone who could not see the page |
| `wiki_map_pins.created_by_id` | `users.id` | nullable; attribution, cleared when the user is deleted |
| `wiki_map_fog.page_id` | `wiki_pages.id` | primary key; `ON DELETE CASCADE`, the trash keeps a copy |
| `wiki_page_revisions.campaign_id` | `campaigns.id` | `ON DELETE CASCADE`: a deleted campaign takes its wiki's history |
| `wiki_page_revisions.edited_by_id` | `users.id` | nullable; attribution, cleared when the user is deleted |
| `wiki_trashed_pages.campaign_id` | `campaigns.id` | `ON DELETE CASCADE`: a deleted campaign takes its wiki's trash |
| `wiki_trashed_pages.created_by_id` | `users.id` | nullable; attribution, cleared when the user is deleted |
| `wiki_trashed_pages.deleted_by_id` | `users.id` | nullable; attribution, cleared when the user is deleted |
| `resource_tags.tag_id` | `tags.id` | `ON DELETE CASCADE`; `resource_id` is a polymorphic soft link (not a FK) |
| `armies.user_id` | `users.id` | the army's owner; deleted with them, with its roster file (`purge_user_data`), and moved by a guest merge |
| `armies.game_system_id` | `game_systems.id` | the wargame system it is matched to; **ON DELETE SET NULL** |
| `armies.faction_id` | `factions.id` | its faction; **ON DELETE SET NULL** |
| `publication_links.book_id` | `books.id` | the book a cited publication opens; **ON DELETE CASCADE** |
| `publication_links.created_by` | `users.id` | who set the link; cleared when they are deleted |
| `leagues.organizer_id` | `users.id` | the GM or admin running it; the league is deleted with them (`purge_user_data`) and moved by a guest merge |
| `leagues.game_system_id` | `game_systems.id` | nullable; **ON DELETE SET NULL** |
| `league_members.league_id` | `leagues.id` | **ON DELETE CASCADE** |
| `league_members.user_id` | `users.id` | deleted with the user |
| `league_members.army_id` | `armies.id` | the army the member plays; **ON DELETE SET NULL** |
| `league_games.league_id` | `leagues.id` | **ON DELETE CASCADE** |
| `league_games.player_a_id`, `.player_b_id` | `users.id` | a game is deleted with either player; a guest merge moves it, dropping one between the two accounts merged |
| `league_games.army_a_id`, `.army_b_id` | `armies.id` | the armies it was played with; **ON DELETE SET NULL** |
| `league_games.recorded_by` | `users.id` | who logged it; cleared when they are deleted |
| `league_resources.league_id` | `leagues.id` | **ON DELETE CASCADE**; `resource_id` is a soft link to the book (not a FK), as for `campaign_resources` |
| `league_resource_shares.resource_id` | `league_resources.id` | **ON DELETE CASCADE** |
| `league_resource_shares.user_id` | `users.id` | deleted with the user, and when they leave the league; moved by a guest merge |

## Table reference

### Library - [`backend/models/library.py`](../backend/models/library.py)

| Table | Purpose | Key columns / constraints |
| --- | --- | --- |
| `game_systems` | A game system: a TTRPG (D&D 5e, PbtA, …) or a wargame (Warhammer 40,000, …). | `game_type` is `"ttrpg"` for a system under `books/` and `"wargame"` under the [armory](library-structure.md#the-armory---wargame-books), set by the scan. `name` and `slug` are unique **per game type** (`uq_game_systems_game_type_name`, `uq_game_systems_game_type_slug`; migration 0062), so BattleTech the RPG and BattleTech the wargame are two rows. The scan derives `slug` from the folder name (`backend/indexer/system_slugs.py`): a name made only of letters, digits, spaces, `_` and `-` keeps its plain slug, and any other name adds a short hash of itself (`gunslinger-c485dd`), so `Gun&Slinger` and `Gunslinger` are two systems. A row an older release gave the plain slug moves onto its folder's slug on the next scan. `is_system_agnostic` flags cross-system content; `is_one_page` flags the special one-page/small-RPG collection (both grouped together in the library UI). Metadata (issue #202): `genres` (JSON list; supersedes the legacy scalar `genre`), `dice_materials` (JSON list), `system_family`, `parent_system` (mid-tier grouping, e.g. "Dungeons & Dragons"), `edition` (e.g. "5e"/"Red"; combines with `parent_system` for display), `license`, `year`, `urls` and `character_builder_urls` (JSON lists of `{label, url}`; supersede the legacy scalar `character_builder_url`). System containers (issues #261/#262): `container_kind` (`""`, `"parent"`, `"one-page"`, `"agnostic"`, `"family"`, `"publisher"` or `"generic"`) marks a folder whose children are systems rather than categories (a container's own books - its `shared-library/` folder, issue #446 - sit on the container row itself), `parent_id` self-references the containing system (a soft link, not a foreign key - see [Foreign keys](#foreign-keys)), and `name_is_custom` stops the scanner overwriting a user-renamed system on rescan. Grimoire Codex DB (issue #35): `codex_id` (nullable, indexed `ix_game_systems_codex_id`) is the id of the [Grimoire Codex DB](codex.md) record the system is linked to - an id in another service, not a foreign key, so nothing enforces that it still exists there. Access control (issue #258): `access_level` (`""`/`"gm"`/`"admin"`) is the middle tier of the cascade - it hides the system itself and every book under it that sets no level of its own. Unlike `books.access_level` it has no NULL/inherit state, since a system sits at the top of the cascade. |
| `books` | One PDF/document in the library. | `filepath` unique. `game_system_id` FK. `game_type` (indexed `ix_books_game_type`) is copied from the book's system by the scan, so listing one game type's books needs no join. Index `ix_books_indexer_queue` on `(indexed, mime_type)` drives the indexer. `indexed`/`index_failed`/`is_missing` track scan state. `index_error` holds the failure message, or the sentinel `image-only` (no text layer, OCR unavailable) / `ocr` (indexed via OCR) / `ocr-failed` (OCR gave up on it, below). `ocr_pending` (indexed `ix_books_ocr_pending`) flags a scanned PDF queued for deferred OCR; `ocr_pages_done` is the per-page OCR checkpoint so a long book resumes rather than restarts after an interruption. `ocr_pages_skipped` counts pages the OCR worker gave up on (exceeded `OCR_PAGE_TIMEOUT`, or crashed the isolated worker). It is tracked separately because `ocr_pages_done` advances for skipped pages too — that is what stops one pathological page re-looping the book forever — so without it a book that is `indexed` with most of its text missing is indistinguishable from a clean read (issue #450). Surfaced in the API so the UI can badge a partly-read book. `ocr_failed_runs` counts OCR runs in a row in which every page sampled from a queued scan failed (a PDF MuPDF can't rasterise, not a missing language), and `ocr_failed_languages` records the languages they used; after three the book leaves the queue as `index_error = 'ocr-failed'`, `indexed` true (so a library scan leaves it be, as with `image-only`) and its own text layer indexed, rather than being sampled again on every run. A manual Re-OCR clears both, and so does a startup that would read it with different languages, which drops the kept text and queues it again (migration 0079). `ocr_dpi` is an optional per-book OCR resolution override (NULL = global `OCR_DPI`), set when a book is re-OCR'd at a higher DPI via `POST /api/books/{id}/reindex`. `cover_image` is a bare filename under `DATA_PATH/book_covers/` (`{id}_{digest}.webp`) for a cover uploaded through the UI, or `""`; it replaces the generated thumbnail wherever the book's cover is used, and the digest doubles as the cover's cache-busting version (migration 0058). `has_thumbnail` stays scanner state - whether a thumbnail was generated - and a custom cover never sets it. `text_pages` is how many pages yielded text from the book's own text layer when it was last indexed (NULL when not known; a manual Re-OCR clears it, which also tells the OCR worker to read the whole book without sampling it for artwork). It lets the API's `can_reocr` tell a scan carrying a few text pages from a real text book without counting the book's indexed pages; migration 0056 backfilled it for books indexed from their own text. Metadata (issue #202): `artists` and `genres` (JSON lists), `isbn`, `product_code` (the publisher's catalogue number / SKU, e.g. `PZO9001` - issue #479), `version`, `language` (one of the fixed list in `backend/models/languages.py`, stored lowercase - `english` - or `""`; a `@validates` hook on the model resolves every write, and migration 0071 rewrote the free-text values that came before), `license` (per-book override of the system license - an OGL SRD inside a proprietary system), `urls` (JSON list of `{label, url}`; supersedes the legacy scalar `publisher_url`), and a variable-precision publication date `year`/`month`/`day` (all nullable - `year` may stand alone). Content identity (issue #284): `content_hash` (SHA-256 hex, indexed `ix_books_content_hash`) with `file_mtime` + `file_size` as the cheap gate - the scan only re-hashes when the stat signature changes, and the hash then tells a replaced file (same path, new bytes) from a moved one (new path, same bytes). NULL on rows predating the feature; backfilled on the next scan and deliberately not treated as a change. Variant grouping (issues #304, #306): `variant_parent_id` (soft self-link, indexed `ix_books_variant_parent_id`) points at the entry this book is a version of - a printer-friendly cut, a form-fillable sheet, an older release. A row with it set is hidden from listings, counts, and search but stays reachable by id. `variant_kind` is one of the closed set in `backend/models/variants.py`; `variant_label` is free text ("v1.0.1"). Only two levels are allowed - a variant may not itself have variants. Access control (issue #258): `access_level` (indexed `ix_books_access_level`) is **three-state** - NULL means *inherit*, so the cascade continues to the system and then the category default, while `""` is an *explicit* open that ends it and `"gm"`/`"admin"` restrict. The NULL/`""` distinction is what lets a freely-shared book stay visible inside a restricted system, so readers must use `models.access.is_inherit` rather than a falsiness check. Grimoire Codex DB (issue #35): `codex_id` (nullable, indexed `ix_books_codex_id`) is the id of the linked [Grimoire Codex DB](codex.md) record, set when a Grimoire Codex DB lookup is applied or a new Grimoire Codex DB record is approved straight away; like the system's, it is not a foreign key. Date added (issue #199): `added_at` (indexed `ix_books_added_at`) is when the book first appeared in the library - set on insert, kept through a move or an in-place replacement (both reuse the row). Migration 0040 backfilled it from `created_at`. It is NULL for the library's **first import** - the scan that brings a fresh install's library in - so the whole library is not badged as new; the `library.first_import_done` app setting (or any dated row) marks that import as over (see `backend/indexer/added_dates.py`). It is also NULL for a legacy row with no `created_at` to backfill. The UI treats NULL as "before tracking began". It drives the "new" badge, the date-added sort, and the `/api/books` `added_since` filter. Paged browsing (issue #221): `sort_title` (natural sort key of `title`) and `folder_path` (the directory part of `relative_path`), derived and backfilled as on the media tables (see below), back `ix_books_browse_folder` on `(game_system_id, variant_parent_id, category, folder_path, sort_title)` - a system's shelf grouped by category and subfolder, and one folder's books in title order - and `ix_books_browse_title` on `(game_system_id, variant_parent_id, sort_title)` for the flat shelf. `ix_books_live` on `(id, variant_parent_id)` answers the per-tag live-link counts from the index alone. |
| `factions` | One army of a wargame system (Necrons, Stormcast Eternals, …), read from the armory's folders (`backend/indexer/factions.py`; model in [`backend/models/factions.py`](../backend/models/factions.py)). | `game_system_id` FK, `parent_id` (sub-factions: Blood Angels inside Space Marines). `slug` is the slug path from the system root (`space-marines--blood-angels`), unique per system (`uq_factions_system_slug`), so two parents can each hold a child of the same name. |
| `book_factions` | Books ↔ factions, many-to-many: a book can cover several armies and an army has many books. The scan links a book to its innermost faction folder; the parents are implied. | Primary key `(book_id, faction_id)`; index on `faction_id`. Both sides cascade. |
| `book_system_links` | A book shown on another system's shelf besides its own (issue #446; model in [`backend/models/book_links.py`](../backend/models/book_links.py)) - a symlink, so the book stays one row with one set of tags, bookmarks and progress. Added and removed through `POST`/`DELETE /api/books/{id}/systems`, never by the scan, so links survive rescans and a moved book keeps them. | Primary key `(book_id, game_system_id)`; index `ix_book_system_links_game_system_id`. `created_at`. `category` (nullable `VARCHAR(100)`, migration 0091): the category the book stands under on the linked shelf; null uses the book's own (issue #1062). Both sides cascade (migration 0067). A link to the book's own system - left when a move takes the book there - is ignored. |
| `book_folders` | Folder tags for a book subcategory folder path (`{system_id}/{category}/{subfolder…}`), editable inline on the system page and surfaced on the tags page under Books. `tags` stores internal keys (display comes from the `tags` catalog); `tags.json` applies additively. | `path` unique. |
| `folder_naming_rules` | A filename pattern for the books under one library folder (issues #521, #522): the scanner reads new books' titles (and blank publisher, version, year, ISBN, product code, authors) out of their filenames with it, and the admin can rename files onto it. See [Filename rules](filename-rules.md). | `path` unique - the folder's library-relative path on disk (`books/D&D 5e`), not a `book_folders`-style logical path. `pattern` is the pattern source. No foreign keys; the nearest covering folder's rule applies. A file-manager rename or move of the folder rewrites `path` (a rule already on the destination wins), and deleting the folder deletes the rule. |
| `genres` | Curated genre lookup, tiered via a self-referential `parent_id` (e.g. Cyberpunk → Science Fiction). | `name` unique. `is_default` marks seeded rows; `sort_order` orders siblings. Children cascade-delete. |
| `system_families` | Curated system-family / engine lookup (PbtA, d20, Year Zero, …). | `name` unique. `is_default`, `sort_order`. |
| `parent_systems` | Curated parent-system lookup - the mid tier between a `system_family` and a concrete system (e.g. "Dungeons & Dragons"). | `name` unique. `is_default`, `sort_order`. Seeded empty. |
| `licenses` | Curated license lookup (OGL, ORC, CC-BY, Proprietary, …), used by systems and per-book overrides. | `name` unique, `VARCHAR(150)` like `parent_systems.name`. `is_default`, `sort_order`. |
| `dice_materials` | Curated dice / materials lookup for the system picker. | `name` unique. `group` (`Dice`\|`Cards`\|`Other`\|`Custom`). `is_default`, `sort_order`. |

### Media - [`backend/models/media.py`](../backend/models/media.py)

All three media tables carry the same `variant_parent_id` / `variant_kind` /
`variant_label` columns as `books` (see above), each with an
`ix_<table>_variant_parent_id` index (named `ix_<table>_variant_parent` before migration 0055). Every collection uses them for an alternate
cut of the same file, but the `variant_kind` vocabulary is *scoped per
collection* (`VARIANT_KINDS_BY_TYPE` in `backend/models/variants.py`): maps get
gridded/gridless plus Universal VTT and video/image, tokens get colour
variations, audio gets remix/slowed/sped-up, models get presupported/unsupported and
split/merged, and books keep the print-shape
kinds. The column itself is unconstrained, so a row written before the
vocabulary was scoped may hold a kind its collection no longer offers; the
service layer lets such a row keep its value but refuses to write that pairing
to any other row.

**Paged browsing (issue #221).** Each media table also carries two columns
derived from ones it already has, kept current by ORM events
(`backend/models/browse.py`) and backfilled by migration 0041: `sort_name`, a
natural sort key of `filename` ("Map 2" before "Map 10", case- and
accent-folded - SQLite has no such collation), and `folder_path`, the directory
part of `relative_path` with a trailing slash (`maps/Swamps/Bog/`). They back
the browse indexes the gallery queries read: `ix_<table>_browse_folder` on
`(variant_parent_id, folder_path, sort_name, filename, id[, is_explicit])` and
`ix_<table>_browse_name` on `(variant_parent_id, sort_name, folder_path,
filename, id[, is_explicit])` - covering, so a search or tag filter scans the
index rather than fetching every row it tests - plus `ix_<table>_browse_added`
`(variant_parent_id, added_at, sort_name)`, `ix_<table>_browse_size`
`(variant_parent_id, file_size, sort_name)`, and `ix_<table>_live` on
`(id, variant_parent_id)` for the per-tag live-link counts. `is_explicit` is in
the covering indexes on `tokens` and `models_3d`, the tables that have it.

None of these tables carry foreign keys; they are linked to campaigns polymorphically via
`campaign_resources`.

`generic_maps`, `tokens` and `audio` also carry `source_system_id` (indexed) and
`source_category` (issue #1008). Both are NULL for a file in the collection's own folder.
With the `book_folder_media_in_galleries` setting on, the scan also registers files from
maps, tokens and audio folders under `books/` and `armory/`, and records there the game
system whose folder holds the file and the category its shelf files it under - a soft
reference, like `variant_parent_id`, kept current by every scan. The shelf's access
restrictions are resolved from them (or from the `books` row at the same `filepath`, when
there is one), and a row no folder claims any more is deleted by the scan that walked it.

| Table | Purpose | Key columns / constraints |
| --- | --- | --- |
| `generic_maps` | A map image not tied to a system. | `filepath` unique. `content_hash`/`file_mtime` and `added_at` as on `books`. `grid_width`/`grid_height`/`grid_px` are a **manual grid override** (issue #125): all three nullable, and NULL means "no override" — the API falls back to inferring the grid from the filename, DPI, or pixel dimensions. Floats rather than ints because maps commonly bleed a partial cell past the nominal grid (a 33×24 map with a quarter-cell margin is really 33.25×24.25), and UVTT's own `map_size` is numeric. Distinct from the free-text `grid_size`, which is a display label. `vtt_data` holds **authored Universal VTT geometry** (issues #126/#127) — walls, portals, lights and environment drawn in the in-app editor — as one JSON document; NULL means nothing has been authored. It lives here rather than in a sidecar file beside the image because the library is routinely mounted read-only and authoring must never write into it; the export endpoint builds a `.uvtt` from this column on demand. Coordinates are stored in grid units (as the format itself uses) alongside the `pixels_per_grid` they were authored at, since everything is scale-relative and a replaced or resized source image would otherwise invalidate them undetectably. |
| `tokens` | A token image for use on maps. | `filepath` unique. `is_explicit` gates by user preference. `content_hash`/`file_mtime` and `added_at` as on `books`. |
| `models_3d` | A 3D printable model (miniature, terrain). | `filepath` unique. `is_explicit` gates by user preference. `content_hash`/`file_mtime` and `added_at` as on `books`. `triangle_count` is read from the binary STL header (0 when unknown). `thumbnail_pending` marks a mesh too heavy to rasterise during the scan; the deferred thumbnail queue renders it afterwards (mirrors `books.ocr_pending`). `is_supported` is **tri-state**: true presupported, false unsupported, NULL when the scan could not tell — defaulting it to false would assert something about every model in a library that does not use the naming convention. |
| `model_3d_folders` | Tags applied to a model folder path. | `path` unique. Mirrors `map_folders`/`token_folders`/`audio_folders`. |
| `audio` | An audio track. | `filepath` unique. Embedded metadata (`title`, `artist`, `duration`, …) populated by the indexer. `track_number`/`disc_number` are the track and disc tags: `0` when the file has none, `NULL` on a row not yet rescanned since they were added (the next scan reads them once). `content_hash`/`file_mtime` and `added_at` as on `books`. `cover_image` is a bare filename under `DATA_PATH/audio_covers/` for a cover set through the UI, which takes precedence over folder art and embedded tags; `has_artwork` is true when any of the three is available. |
| `map_folders`, `token_folders`, `audio_folders` | Folder tags for a media folder path. `tags` is a JSON list of tag **internal keys**; display casing comes from the `tags` catalog. `tags.json` applies additively (adds keys, never removes/overwrites) since the library is read-only. | `path` unique. |

### Users - [`backend/models/users.py`](../backend/models/users.py)

| Table | Purpose | Key columns / constraints |
| --- | --- | --- |
| `users` | An authenticated account. | `username` unique regardless of case (a unique index on `lower(username)`, created at start-up once no two accounts differ only in case). The database's `lower()` folds less than Python does (SQLite's only A-Z), so sign-in matches on `username_folded` (indexed) instead: the username after NFKC and full Unicode case folding (`sql_functions.fold_text`), kept in step by the model whenever `username` is set; migration 0060 backfilled it, and start-up fills any account written without the model. `email`, `opds_token_hash`, `calendar_token_hash`, `oidc_subject` unique + indexed. `oidc_issuer` (text, nullable, migration 0090) is the `iss` of the provider the account was linked through; sign-in matches `oidc_subject` only together with it (see [Changing provider](oidc.md#changing-provider)). NULL on a linked account (every link made before 0090) takes the issuer of the next OIDC sign-in. The admin actions **Keep sign-in links** and **Forget links from other providers** set it to the configured issuer on every link, or clear the links made through another. The OPDS and calendar feed tokens are never stored as themselves: `*_token_hash` is an HMAC-SHA256 under a key derived from `SECRET_KEY`, which feed requests are matched on, and `*_token_sealed` (text) is the token encrypted under another `SECRET_KEY`-derived key so its owner can copy the URL again - see [Security](security.md#feed-and-share-tokens-at-rest). The calendar token authenticates the campaign calendar (ICS) feeds, which cannot send an `Authorization` header; it is deliberately separate from the OPDS token and the JWT so it can be rotated on its own, and is null until the user first requests a subscription URL. `role` ∈ `admin`/`gm`/`player`/`guest`. `is_guest` marks code-only guest accounts, and `guest_scope` which side of the app one reaches: `ttrpg` (a campaign's guest - every guest made before migration 0065) or `wargame` (a league's); NULL for a full account. A campaign guest's sign-in code is on its `campaign_members` row; a league guest's is on the account, as `guest_code_hash` (unique, indexed) and `guest_code_sealed`, stored like the feed tokens, so it outlives the league. `api_keys_enabled` lets a non-admin hold [API keys](api.md#api-keys) (off by default; admins always may). `share_links_enabled` is the [share link](sharing.md) override: NULL follows the role default, true/false grants or refuses it whatever the role. `explicit_locked` is set when `allow_explicit` was turned off *for* the user - by an admin, the seed file or the OIDC `viewNSFW` permission - so their own preferences can't turn it back on; turning it on from any of those clears it. `theme_mode` ∈ light/dark/system and `theme_id` names an installed `user_themes` row - both nullable, meaning the built-in dark palette. These hold the choice for the default app mode (Grimoire); `theme_by_mode` JSON holds `{app_mode: {mode, theme_id}}` for any other. `sidebar_stats` (JSON, nullable, migration 0075) is the user's own [sidebar stats layout](api.md#sidebar-stats-layouts) - up to 10 `/api/stats` field names in order, chosen under Settings → Preferences; NULL follows the admin's default, the `sidebar_stats` app setting, and `[]` shows no stats. `last_login_at` and `last_active_at` (nullable, NULL = never) back the "Last active" column on the admin users list (issue #576): a new session sets both, and a token refresh or API-key use moves `last_active_at`, at most every 5 minutes. Migration 0054 backfilled them from `auth_sessions`. |
| `bookmarks` | Per-user page/text bookmark in a book. | FKs `user_id`, `book_id`. Index `ix_bookmarks_user_book` on `(user_id, book_id)`. |
| `favorites` | Per-user favorite across books/maps/tokens/audio/models. | FK `user_id`. Polymorphic `(item_type, item_id)`. **Unique** `(user_id, item_type, item_id)`. |
| `saved_filters` | Per-user named sort/filter preset for a library scope. | FK `user_id` (indexed). `scope` ∈ systems/books/armory-systems/armory-books/maps/tokens/audio/models. `state` JSON holds the sort/filter object. `is_default` marks the per-scope landing view (at most one per scope, enforced in the router). **Unique** `(user_id, scope, name)`. |
| `pins` | A folder or game system one user keeps one click away, shown at the top of a browse view. | FK `user_id` (indexed). `collection` ∈ systems/maps/tokens/audio/models is the view. `target` is a game system's id for `systems`, otherwise a collection-relative folder path (no leading or trailing slash) - a soft link either way, not a FK, so a pin survives a rescan replacing the rows in its folder and a missing target is simply not shown. Listed oldest first. **Unique** `(user_id, collection, target)`. Added by migration 0061. |
| `audio_sets` | Per-user named playlist or soundboard, saved from the live queue/board. | FK `user_id` (indexed). `kind` ∈ playlist/soundboard. `entries` JSON is the ordered `[{audio_id, loop}]` list; `loop` is meaningful only for a soundboard pad. `layout` JSON holds the soundboard grid `{cols, rows}` and is null for a playlist. Entries store audio ids only — titles are resolved against `audio` on read, and an entry whose track is gone is skipped and counted rather than failing the load, so `audio_id` is a soft link (not a FK). **Unique** `(user_id, kind, name)`, so a playlist and a soundboard may share a name while re-saving a name updates in place. |
| `user_access_grants` | An override letting one user reach restricted content (issue #258). | FK `user_id` (indexed). `scope_type` ∈ system/book with `scope_id` (indexed) naming the target; `level` is the ceiling the grant raises the user to *within that scope*. `scope_id` is deliberately **not** a foreign key - it addresses two different tables depending on `scope_type`, which no single FK can express - so a deleted book or system leaves a harmless orphan that can never match. Only GMs may hold grants, enforced on both the write path and every read. **Unique** `(user_id, scope_type, scope_id)`. |
| `folder_access_rules` | A minimum role for every book beneath one library folder (issue #772), so a GM's guide filed with a system's core books can be kept from players without restricting the core category. | `path` unique - the folder's library-relative path on disk (`books/D&D 5e/Core/GM`), like `folder_naming_rules`. `level` ∈ gm/admin, never open. No foreign keys. A book with no level of its own resolves to the stricter of its system/category level and the strictest rule covering its path. A file-manager rename or move of the folder rewrites `path` (the stricter rule wins when the destination had one), and deleting the folder deletes the rule. |
| `user_themes` | A colour theme installed by one user, for that user only. | FK `user_id` (indexed). `tokens` JSON holds the `{name: colour}` map, re-validated against the token allowlist on read as well as write. `mode` ∈ light/dark is the primary colour mode; `variants` JSON holds `{colour_mode: {token: colour}}` so one theme can pair a light and a dark palette (a row predating it is read as single-mode, using `tokens`). `app_mode` ∈ grimoire/codex is which app mode the theme was built for (a preference, not a restriction). `source_id`/`source_url`/`source_version` record a downloaded theme's provenance and are null for one written in the app. **Unique** `(user_id, theme_id)`. |
| `character_schemas` | A character sheet definition installed by one user, for that user only (issue #129), or for everyone. | FK `user_id` (indexed, **nullable**): null is a **server-wide** sheet an admin installed for every account (migration 0076); a user's own row for the same `schema_id` wins over it. `document` JSON holds the whole schema - `fields`, `computed`, `layout`, and the optional `layout_html`/`styles` pair - stored as one blob because the engine reads it whole on every render and because normalising it would mean a migration every time the schema language grows a key. It is re-validated on read as well as write, so a row edited directly in the database is no more dangerous than an uploaded file. `system` is display-only free text, kept out of the document so the picker can group by it without parsing every schema. `version` is what the document claims; `source_id`/`source_url`/`source_version` record a downloaded schema's provenance and are null for one written in the app. Per-user for the same reason as `user_themes`: a schema is small, and one person editing their sheet must not change anyone else's. **Unique** `(user_id, schema_id)`, and `uq_character_schemas_server`, a partial unique index on `schema_id` `WHERE user_id IS NULL`, keeps one server-wide row per sheet (NULLs never compare equal, so the constraint alone cannot). |
| `user_importers` | A character importer one user installed for their own account. | FK `user_id` (indexed). Only an importer that reads uploaded files with YAML - no script, no `url` - may be held here; one that fetches links or runs code is a server-wide add-on under `DATA_PATH/add-ons/`. `manifest` JSON is the downloaded YAML, re-validated (and re-checked as user-installable) every time it is loaded, so an edited row cannot smuggle in a script or a fetch URL. `version`, `source_url` and `sha256` record what was installed and from where, for updates. A server-wide copy of the same importer takes precedence. **Unique** `(user_id, importer_id)`. |
| `characters` | One character, owned by a user and answering to one schema (issue #129). | FK `user_id` (indexed). `data` JSON holds the field values. Computed values are deliberately **not** stored - they are derived from `data` on every read, so a corrected formula immediately fixes every character built on it rather than leaving stale numbers behind. `schema_ref` (indexed) stores a schema's `schema_id` **string, not a foreign key**: a character must survive its schema being uninstalled and reinstalled (same id, new row), and a player must be able to keep a sheet whose schema they have temporarily removed. A dangling ref renders as a read-only raw-data view, which is why it is not enforced at the database level. `campaign_id` (indexed, nullable) scopes a character to a table: the campaign's owner and accepted members may **read** the sheet, but editing stays with the character's owner - unless `gm_can_edit` (boolean, default false) is on, which lets the campaign's owner edit it too; it is reset whenever `campaign_id` changes, including when its campaign is deleted and the key's `ON DELETE SET NULL` unlinks it - and a character may only be placed in a campaign its owner owns (a GM or personal campaign) or has joined. Nullable because a character may exist before a campaign does and can outlive the game it was made for. Nothing limits a player to one character per campaign; `status` (`active`, `retired` or `dead`, default `active`) is how a fallen character stays beside its replacement rather than being deleted. `portrait_path` holds a filename under `DATA_PATH/character_portraits/` rather than a path, matching the campaign character-art pattern, so moving that directory is not a migration. `portrait_crop` (JSON, nullable) is the player's framing of it - `{x, y, zoom}`, a focus point in percent and a zoom - and null means centred. A sheet's `image` fields store a filename in `data` the same way; the files live in `DATA_PATH/character_images/<character id>/`. |
| `content_packs` | One installed pack of catalog content — spells, classes, feats — for a game system (issue #131). | **Server-wide, not per user**: a schema is a small document so a copy per account costs nothing, but an SRD spell list is not, and nobody edits an SRD entry in place (editing means forking into a ruleset). `pack_id` unique (a table constraint) + indexed (`ix_content_packs_pack_id`, non-unique). `schema_id` (indexed) names the sheet the pack supplies content for and is deliberately **not** a foreign key — schemas are per user, so there is no single row to point at, and a pack may legitimately be installed before anyone installs the matching sheet. `license`/`license_url`/`attribution` are rendered verbatim; a pack setting a licence without an attribution is refused at load, because several open licences mandate exact wording. `directory` is the folder under `DATA_PATH/character-content/`, which is the source of truth — these rows are a denormalised index of it. `content_types` (JSON, nullable, migration 0076) holds the content types the pack's `_meta.json` declares itself, validated like a sheet's; they sit under the sheet's own when entries are coerced and indexed. |
| `system_content_packs` | A content pack linked to a library system, filling its compendium (issue #835). | Composite PK `(game_system_id, pack_id)`; `pack_id` indexed. FK `game_system_id` **ON DELETE CASCADE**. `pack_id` is the pack's string id, deliberately not a FK to `content_packs.id`: those rows are an index of the pack's directory, rebuilt from disk, so uninstalling and reinstalling a pack keeps its links. Many-to-many - one system may link several packs, one pack several systems. |
| `system_character_sheets` | A character sheet linked to a library system - the sheets its players use (issue #835). | Composite PK `(game_system_id, schema_id)`; `schema_id` indexed. FK `game_system_id` **ON DELETE CASCADE**. `schema_id` is a soft link, as `characters.schema_ref` is: a sheet is installed per user or server-wide, so there is no one row to point at. |
| `content_entries` | One catalog entry a character can reference (issue #131). | FK `pack_id` (indexed, **ON DELETE CASCADE**, declared on the model too): entries exist only as an index of their pack's JSON, so dropping the pack drops them - `packs._forget` deletes only the pack row and relies on it. `data` JSON holds the entry as authored; `name` is denormalised out of it (whichever field the content type names as its `identity_field`) so the catalog sorts without reading every blob. `source` records which pack an entry came from, as a character's `_source` does. **Unique** `(pack_id, content_type, entry_id)` — one pack cannot define `fireball` twice, but two packs for the same system may each supply it, and constraining it more tightly would make installing a second pack fail rather than offer a choice. Index `ix_content_entries_lookup` on `(schema_id, content_type)`, the catalog's main query. Characters reference entries softly by id, so uninstalling a pack leaves a character's choices intact and they resolve to a "missing" marker the sheet explains. |
| `rulesets` | A named set of catalog entries — an SRD, a supplement, a table's house rules (issue #132). | Scoped by `campaign_id` and `owner_id`: a **campaign** ruleset is read by everyone at that table and edited by the campaign's GMs; a **personal** ruleset (`owner_id` set, indexed) is read and edited by that one user alone, and is where an imported character's embedded content lands; a **server** ruleset (both null) is created by an admin and available in every game. That split is the point — it expresses "these two games run the same system with different allowed content", which a per-user model could not. FK `campaign_id` is indexed and `ON DELETE CASCADE`: the content existed to serve that table. `schema_id` (indexed) is **not** a foreign key, matching `content_packs` — schemas are per user, so there is no single row to point at. `license`/`license_url`/`attribution` are rendered verbatim, and an import copies a pack's credit onto the ruleset so SRD content stays attributed. `source_pack_id` records the filesystem pack a ruleset was imported from, distinguishing an imported SRD from one typed by hand. |
| `ruleset_entries` | One entry in a ruleset — a spell, a class, a feat. | The same shape as a `content_entries` row — same content type, same validation, same renderer — but editable and scoped to a table. FK `ruleset_id` (indexed, cascading). **Unique** `(ruleset_id, content_type, entry_id)`: one ruleset cannot define the same entry twice, while two rulesets may each carry their own `fireball`, which is what scoping them is for. Index `(schema_id, content_type)` serves catalog browsing. `forked_from` records the source as `"<source>:<entry_id>"`, so a variant traces back to the SRD entry it started as. Deleting a row leaves referencing characters intact: references are soft, so the sheet marks the entry missing rather than losing it. |
| `auth_sessions` | One login session - the unit of revocation behind refresh tokens (issue #157). | FK `user_id` (indexed). `refresh_token_hash` is a SHA-256 of the refresh token, unique + indexed (the token itself is never stored). `previous_token_hash` keeps the immediately-replaced hash so a replay of a rotated token is detectable, and is cleared on revoke. `origin` ∈ password/guest/oidc. `user_agent` truncated to 255 chars. `revoked_at` null while live; `expires_at` is the idle deadline, extended on each rotation. Index `ix_auth_sessions_user_revoked` on `(user_id, revoked_at)`. Rows are deleted by `session_purger` once expired or revoked more than 7 days ago. |

### Tags - [`backend/models/tags.py`](../backend/models/tags.py)

Application-wide tags shared across systems, books, maps, tokens, and audio (issue
#235). Item tags are written through each resource's own update endpoint, which
mirrors them into these tables via the [`backend/services/tag_service/`](../backend/services/tag_service/) package (`_resources.py`). (Folder-level
tags on `*_folders` remain JSON on those rows and are a separate concept.)

| Table | Purpose | Key columns / constraints |
| --- | --- | --- |
| `tags` | A shared tag. | `internal` unique (lowercased match key; usually stable, but a rename that changes the display's normalized form re-keys it, merging on collision). `display` (human casing, editable on the tags page). `category` - the single resource type it belongs to (`system`/`book`/`map`/`token`/`audio`) or `shared` once used across more than one type (auto-promoted by the tag service). The tags API reports an *effective* category that also factors in folder-tag usage (incl. book folders), so a stored `book` tag that also appears on a map folder is reported as `shared`. |
| `resource_tags` | Polymorphic link between a tag and a tagged resource. | FK `tag_id` (`ON DELETE CASCADE`). Polymorphic `(resource_type, resource_id)` where `resource_type` ∈ system/book/map/token/audio. **Unique** `(tag_id, resource_type, resource_id)`. Indexes `ix_resource_tags_resource` on `(resource_type, resource_id)`, `ix_resource_tags_tag` on `tag_id`, and `ix_resource_tags_type_tag` on `(resource_type, tag_id, resource_id)` - covering for a type's per-tag counts and the browse views' tag filters (issue #221). |

These tables are the sole source of item tags: the legacy per-row JSON `tags`
columns on `game_systems`/`books`/`generic_maps`/`tokens`/`audio` were backfilled
into them (migration 0008) and then dropped (migration 0009). Folder tables
(`*_folders`) still keep their own JSON `tags` - folder tagging is a separate,
path-keyed feature.

### Campaigns - [`backend/models/campaigns.py`](../backend/models/campaigns.py)

| Table | Purpose | Key columns / constraints |
| --- | --- | --- |
| `campaigns` | A GM-run or personal campaign. | FKs `owner_id`, `parent_campaign_id` (self), `system_id`. `system_name` is a free-text fallback when `system_id` is null. `owner_id` is one of the campaign's GMs; the others are `campaign_members` with `role` `gm`, so ask [`services/campaigns/access.py`](../backend/services/campaigns/access.py) who runs a campaign rather than comparing it. `labels` (JSON list, migration 0093) holds any of the [campaign labels](api.md#campaign-labels). `secrets_author_id` (nullable, migration 0093, a plain id with no FK) is whose the stored secrets naming no author are, set when a campaign first changes hands; null means the owner's. `is_gm_campaign` distinguishes group from personal (promoted one-way via `POST /:id/convert-to-group`). `is_archived` (NOT NULL, default false) + `archived_at` hide the campaign from listings and freeze it read-only. `banner_path` is a filename under `DATA_PATH/campaign_uploads/banners/`; `banner_focus_y` (0-100, default 50) is where that image sits vertically in the 2:1 hero, and resets to 50 when the banner is removed. `owner_token_path` is the owner's own VTT token under `DATA_PATH/campaign_uploads/tokens/` - the owner has no `campaign_members` row to keep one on, as a player keeps theirs in `character_token_path`; `owner_token_recipe` (JSON) is its token editor [recipe](api.md#token-recipes). |
| `campaign_members` | Someone invited to / in a campaign, as a player or a GM. | FKs `campaign_id`, `user_id`. **Unique** `(campaign_id, user_id)`. `role` (NOT NULL, migration 0093) ∈ `player`/`gm`: an accepted `gm` runs the campaign alongside its owner. The owner is not a member; one who was before the campaign was handed to them keeps the row, unused, and every query for a campaign's people leaves it out. A guest's invite code is stored like the OPDS token - `guest_code_hash` (**unique**, what sign-ins match on) and `guest_code_sealed` (the code encrypted, so the GM can share it again). `character_art_path` and `character_token_path` are separate on purpose: the art is a portrait for the campaign page, the token is the cropped disc for a battlemap, and a character routinely has one without the other. `character_token_recipe` (JSON) is the token editor's [recipe](api.md#token-recipes) for that token, cleared by any upload without one. |
| `campaign_resources` | A book/map/token/file linked to a campaign. | FK `campaign_id`, `category_id`. Polymorphic `(resource_type, resource_id)`. **Unique** `(campaign_id, resource_type, resource_id)`. `visibility` ∈ `public`/`private`/`gm`. |
| `campaign_resource_shares` | A user a `private` resource is shared with. | FKs `resource_id`, `user_id`. **Unique** `(resource_id, user_id)`. |
| `campaign_categories` | GM-defined grouping for notes or resources. | FK `campaign_id`. `kind` ∈ `note`/`resource`. |
| `campaign_files` | A GM-uploaded file attached to a campaign. | FKs `campaign_id`, `uploaded_by_id`. Surfaced via `campaign_resources(resource_type='file')`. `map_copy` marks the copy kept of a deleted library map: `linked` (it was a campaign resource, and only that link decides who reads the copy) or `unlinked` (only embedded or on map pages, which share it with their readers); null for an upload. `token_recipe` (JSON) is set on an image made in the token editor - its [recipe](api.md#token-recipes), so the token can be reopened and the file updated in place. |
| `campaign_schedules` | Session recurrence definition. | FK `campaign_id` **unique** (one-to-one). |
| `session_notes` | Notes for one session of a campaign. | FK `campaign_id`. |
| `player_session_notes` | Per-player scratch pad for a session. | FKs `session_id`, `user_id`. **Unique** `(session_id, user_id)`. |
| `gm_session_notes` | GM internal + shared notes for a session. | FK `session_id` **unique** (one-to-one). |
| `session_availability` | A user's availability for a session date. | FKs `campaign_id`, `user_id`. **Unique** `(campaign_id, user_id, session_date)`. |
| `game_sessions` | One outing of a campaign, from proposal to attendance (issue #138; models in [`backend/models/game_sessions.py`](../backend/models/game_sessions.py), migration 0095). Separate from the recurring `campaign_schedules`. | FKs `campaign_id` (cascades), `gm_id` (which GM runs it), `created_by_id` (both nullable). `status` ∈ `proposed`/`scheduled`/`played`/`cancelled`. `session_date` and `time_local` are local to `timezone`; all three are nullable. `seats` is null for no limit. `updated_at` moves with every change, sign-ups included. |
| `game_session_people` | A player's part in a session. | FKs `game_session_id` (cascades), `user_id`. **Unique** `(game_session_id, user_id)`. `signed_up_at` gives the order seats go in, and is null for someone who came without signing up; `attended` is whether they came. The waiting list is worked out from the order, not stored. |
| `game_session_reports` | A wiki page written about a session. | `page_id` is the primary key but **not** a foreign key, so a page restored from the trash is the session's report again. FK `game_session_id` (cascades). |
| `wiki_pages` | A markdown wiki page in a campaign. | FKs `campaign_id`, `created_by_id`, `parent_id` (self), `category_id` (legacy). **Unique** `(campaign_id, slug)`. `visibility` ∈ `gm`/`gms`/`group`/`members`, interpreted relative to `created_by_id`: `gm` is author-only (labelled "GM only" or "Self only" by who wrote it), `gms` is the author and every GM of the campaign, `group` is campaign-wide read+write, `members` is the share list. `page_type` ∈ `note`/`session`/`map`; a map page's picture is `map_id` (a library map) or `map_file_id` (a campaign file), both soft references with no FK so the page outlives a deleted map as a placeholder. |
| `wiki_page_shares` | A user a `members` ("Private") wiki page is shared with. | FKs `page_id`, `user_id`. **Unique** `(page_id, user_id)`. The row grants read; `can_write` upgrades it to read+write. Write implies read, so there is no write-without-read state - revoking read deletes the row. Rows predating `can_write` default to read-only. |
| `wiki_page_hidden` | A wiki page one user has hidden from their own view. | FKs `page_id`, `user_id`. **Unique** `(page_id, user_id)`. Per-user decluttering, not a permission: available on any page the user can see, and invisible to everyone else. Hiding a parent hides its subtree, derived at read time from `parent_id` rather than stored per descendant. |
| `wiki_page_links` | Resolved `[[wiki link]]` for backlinks. | FKs `campaign_id`, `source_page_id`, `target_page_id`. **Unique** `(source_page_id, target_page_id)`. Rebuilt on every page save, and on a map page whenever its pins change: a non-GM pin's target counts as a link. |
| `wiki_map_pins` | A pin on a map page. | FKs `page_id` (cascades), `target_page_id` (nullable; cleared when a public target is deleted, while a pin to a restricted page is made GM-only or deleted with it), `created_by_id`. `x`/`y` are fractions of the map (0-1). `visibility` ∈ `page` (whoever can see the map page and the target) / `gm` (the campaign's GMs only). |
| `wiki_map_fog` | What a map page's players have not explored yet (issue #138, migration 0094). | One row per page: `page_id` is the primary key and a FK (cascades). `enabled`; the grid as `shape` ∈ `hex`/`hex_flat`/`square`, `size`, `offset_x` and `offset_y`, in fractions of the picture's width; `revealed` (JSON), the `[column, row]` cells players can see. |
| `wiki_page_revisions` | One version of a wiki page: its `title` and `body` as one save, or a run of saves by one person within ten minutes, left it (model in [`backend/models/wiki_history.py`](../backend/models/wiki_history.py)). | FKs `campaign_id` (cascades), `edited_by_id` (nullable; null for a page's text from before history was kept). `page_id` is **not** a foreign key, so a trashed page keeps its history. `visibility` is the page's when saved: an author-only version stays its author's, and a `gms` one the GMs' as well. `shared_with` (JSON, nullable) is the user ids a `members` page was shared with when saved, null at any other visibility: such a version stays with them and the author; one with none, from before it was kept, is the author's alone. Once the page has passed from a GM who stopped being one to the campaign's owner, those two kinds have `visibility` `past`, and only the people in `shared_with`, the old author included, read them. The `gms` versions of pages that GM still has become `past_gms`: whoever is a GM of the campaign reads them, and the author only while they are one. `created_at` / `updated_at` are the first and last save folded in. At most 200 a page. |
| `wiki_trashed_pages` | A deleted wiki page, kept for 30 days so it can be restored. | `id` is the page's own id. FKs `campaign_id` (cascades), `created_by_id`, `deleted_by_id` (both nullable). Holds the page's columns (`parent_id` not a foreign key) plus JSON `shares` (`[{user_id, can_write}]`), `pins` (a map page's own pins), `inbound_pins` (pins elsewhere that linked it, each with the `outcome` of the delete - `unlinked` or `removed`), and `fog` (a map page's `wiki_map_fog` columns, null without any). |
| `wiki_templates` | A reusable starting point for a wiki page, owned by one campaign. | FKs `campaign_id`, `created_by_id`. `body` holds the markdown (with frontmatter). `source_id`/`source_url`/`source_version` record a downloaded template's provenance and are null for authored/uploaded ones. Deliberately **not** unique on anything - a GM may keep several copies of the same community template. |
| `gm_screen_panels` | One tool on a GM's screen for a campaign (issue #764; model in [`backend/models/gm_screen.py`](../backend/models/gm_screen.py)) - one row per panel, so ticking a countdown on one device does not overwrite a panel moved on another. Each GM has a board of their own, which nobody else reads or writes. | FKs `campaign_id` (cascades, migration 0068; index `ix_gm_screen_panels_campaign_id`) and `user_id` (whose board; migration 0093, which gave existing panels to the campaign's owner). `kind` ∈ `note`/`party`/`counter`/`clocks`/`pools`/`scratch`/`initiative`/`reference`/`table`. `x`/`y`/`w`/`h` place it on a twelve-column grid. `config` (the tool's setup, copied with the board) and `state` (what is on it now, reset when copied) are JSON whose shape depends on `kind`, rebuilt by [`backend/services/gm_screen/panels.py`](../backend/services/gm_screen/panels.py) on every write. |

### Armies and leagues - [`backend/models/armies.py`](../backend/models/armies.py), [`backend/models/leagues.py`](../backend/models/leagues.py)

Added by migration 0063. Grimoire ships no points, stat lines or rules text: these hold
only what a user imported or typed.

| Table | Purpose | Key columns / constraints |
| --- | --- | --- |
| `armies` | One player's army list for a wargame. | FK `user_id` (indexed), `game_system_id` and `faction_id` (indexed, both nullable - matched from a roster's game system and catalogue names, or set by hand). `system_name` is the roster's own game system name, kept whether or not it matched: publication links key on it. `points` (recomputed whenever the list changes), `points_limit`, `cost_name` ("pts" almost always). `source` is `battlescribe` (imported from a `.ros`/`.rosz` roster) or `manual`. `data` JSON is the whole parsed list - forces of units with costs, categories, profiles, rules, cited publication and page, nested children - read whole by the army page; a hand-built list has the same shape. `progress` JSON is `{unit_id: {experience, honours, notes}}`, kept apart from the list so it is never confused with what the roster says. The imported file itself is stored as `DATA_PATH/army_rosters/<army id>.ros(z)` (`source_filename` names it for the export), so "Download roster" returns the original bytes. |
| `publication_links` | A publication rosters cite, linked to a library book. | FK `book_id` (indexed, cascade), `created_by`. **Unique** `(system_name, publication)`, `system_name` lower-cased, since two games can each have a "Core Rules". `page_offset` is added to a cited page to reach the PDF page. Shared: set once by a GM or admin, used by every army citing the publication. |
| `leagues` | A group playing a wargame over time. | FK `organizer_id` (indexed), `game_system_id`. `points_limit`, and the league points `points_win`/`points_draw`/`points_loss` (3/1/0 by default) the standings are scored with. `status` ∈ active/finished. |
| `league_members` | A user playing in a league, and the army they registered. | FKs `league_id`, `user_id` (both indexed), `army_id` (must be the member's own). **Unique** `(league_id, user_id)`. A registered army becomes readable to the league's organiser and members. `is_guest` marks a guest the organiser invited. |
| `league_resources` | A library book the organiser shares with a league. | FK `league_id` (indexed); `resource_type` (`book`), `resource_id` (indexed). `visibility` ∈ public/private/organizer - every member, the members in `league_resource_shares`, or the organiser alone; a book restricted by its access level stays `organizer`. `sort_order`. **Unique** `(league_id, resource_type, resource_id)`. Read by the guest content gate (`services/campaigns/access.py`) alongside `campaign_resources`. |
| `league_resource_shares` | A member a `private` league book is shared with. | FKs `resource_id`, `user_id` (both indexed). **Unique** `(resource_id, user_id)`. Only league members may be named. |
| `league_games` | One game between two members. | FK `league_id` (indexed), `player_a_id`, `player_b_id`, `army_a_id`, `army_b_id` (the registered armies when it was logged), `recorded_by`. `score_a`/`score_b` nullable; `result` ∈ `a`/`b`/`draw` from player A's side, derived from the scores when both are given. Standings are computed on read (`services/leagues.py`): league points, then score difference, then score. |

### Duplicates - [`backend/models/duplicates.py`](../backend/models/duplicates.py)

| Table | Purpose | Key columns / constraints |
|-------|---------|---------------------------|
| `duplicate_groups` | One cluster of look-alikes found by a detection run (issue #304). | `scan_id` groups a run's output; rows are replaced wholesale, and the previous run's are deleted only once the new one completes, so the review UI never blanks out mid-scan. The list reads only the run named by the `duplicates.complete_scan_id` app setting, which moves in the same commit, so a run in flight or one that failed is never shown beside it (migration 0085). `group_key` is the SHA-256 of the sorted `member_ids`, stable across re-runs. `confidence` is the strongest signal in the group; `reasons` is a JSON list of `hash`/`metadata`/`text`/`grid`. `edges` is the JSON list of pairwise matches (`{a, b, reason, score}`) the cluster was built from — kept because clustering is transitive and the member list alone cannot say *which* comparisons fired, so review would otherwise invent pairs that never matched. `suggested_parent_id` and `suggested_kinds` pre-fill the resolution form and are advisory only. Index `ix_duplicate_groups_scan_type` on `(scan_id, resource_type)`. |
| `duplicate_dismissals` | A user's standing "these are not duplicates" judgement. | Unique on `(resource_type, group_key)`. Must outlive every future scan or detection re-proposes the same false positive forever. Matching is done **pair-wise** rather than by key: dismissing {A,B} keeps that pair suppressed even when a later scan finds a third copy C, while C still surfaces against both. `dismissed_by` is a soft user reference with no FK - the judgement should outlive the account that made it. A dismissal is swept once any member row is gone, so a recycled id cannot inherit it. |

### Settings - [`backend/models/settings.py`](../backend/models/settings.py)

| Table | Purpose | Key columns / constraints |
| --- | --- | --- |
| `app_settings` | Application-wide key/value settings. | Primary key `key` (string); `value` is text. `oidc_client_secret` is stored encrypted under a `SECRET_KEY`-derived key, never as itself. `variant_filename_rules` holds the library's own variant markers (issue #569) as a JSON list of `{match, value, kind, label, collection}`, in the order they are checked; an unreadable value reads as no rules. `duplicates.complete_scan_id` is the id of the last duplicate scan that ran to the end, whose groups the review list shows. |

### API keys - [`backend/models/api_keys.py`](../backend/models/api_keys.py)

| Table | Purpose | Key columns / constraints |
| --- | --- | --- |
| `api_keys` | A personal key that lets a script or integration call the API as its owner (issue #489). | FK `user_id` (indexed) - the key acts as this user, narrowed by `permissions`. `name` (required, not unique). `key_hash` is a SHA-256 of the full key, unique + indexed - the key itself is never stored, and is returned only by create/regenerate. `prefix` is its first characters (12 for a `grim_` key, 4 for one migrated from the old plaintext `stats_api_key` setting), kept for display. `permissions` JSON is `{permission: "read"\|"write"}`, where `"*"` sets a floor for every permission; an absent permission means no access. `last_used_at` is written at most once a minute per key; `expires_at` null means never. A row with `client_id` set (indexed) is an **OAuth grant** for `/mcp` (issue #906): an MCP client a user approved, which holds tokens instead of a key. Its `key_hash` is the hash of a value nobody was given, and `api_keys.authenticate` refuses grant rows outright. `access_token_hash` and `refresh_token_hash` (SHA-256, unique + indexed) with `access_expires_at` / `refresh_expires_at` are its current tokens; `prev_refresh_hash` (unique + indexed) is the refresh token just replaced, accepted until `prev_refresh_until` so two refreshes sent at once both succeed. All are null for an ordinary key. |
| `oauth_clients` | An MCP client that registered itself through OAuth dynamic client registration (issue #906). [`backend/models/oauth.py`](../backend/models/oauth.py) | `client_id` PK (a UUID the server issues). `info` JSON is the registered metadata (redirect addresses, grant types, name) without the secret; `client_secret_hash` is a SHA-256 of the secret, which is never stored. `client_name` copied out for display. `created_at` (indexed) and `granted_at` (the last approval, null until one) decide how long a client with no grant in `api_keys` is kept: an hour if it never started a sign-in, a day if it was never approved, 30 days after its last approval otherwise, so a client that reuses its registration can be approved again. Expired sign-in requests and grants whose refresh token has expired are deleted first, so neither keeps a client. No user FK - registering grants nothing. |
| `oauth_codes` | One OAuth authorization request for `/mcp`, from `/authorize` through the user's approval to the code exchange (issue #906). [`backend/models/oauth.py`](../backend/models/oauth.py) | FK `client_id` → `oauth_clients` (indexed). `request_hash` (unique + indexed) is a SHA-256 of the id the consent page is opened with. Approving sets FK `user_id` (indexed, nullable until then), `permissions` JSON (as on `api_keys`) and `code_hash` (unique + indexed), in one conditional update; the exchange sets `used_at` the same way, so neither can happen twice. `params` JSON holds what `/authorize` validated (redirect address, PKCE challenge, state, scopes, resource), a SHA-256 of the browser cookie `/authorize` set (`browser`; only that browser can answer the request) and, once exchanged, the grant's id, so a code presented again revokes that grant. `expires_at` (indexed): 10 minutes pending, 5 once approved; expired rows are deleted on the next `/authorize`. Deleted with the user, never moved by a guest merge. |

### Connectors - [`backend/models/connectors.py`](../backend/models/connectors.py)

| Table | Purpose | Key columns / constraints |
| --- | --- | --- |
| `connector_connections` | One user's key for one server of a [connector add-on](connectors.md)'s service - a service Grimoire sends content to, such as a virtual tabletop (migration 0092). A user has at most one for the server's own address and any number (up to 20) of their own. | FK `user_id` (indexed); `connector_id` is the add-on's id; unique on `(user_id, connector_id, address)`. `label` is the user's name for one of their own servers, empty for the server's own. `credential_sealed` (text, NOT NULL) is the key encrypted under a key derived from `SECRET_KEY` (`token_vault.seal_secret`), which backups do not hold; the key itself is never stored or returned. `credential_hint` is its last four characters, or empty for a short key. `address` is the address the key was saved for, and `uses_instance` whether that was the server's own (set by an admin); a key is only sent to the address it was saved for. `account` is who the key belongs to on the service, when it says. `checked_at` is the last time the key worked. Deleted with the user, never moved by a guest merge, and deleted for every user when the add-on is uninstalled. |
| `connector_sends` | What a user sent through a connector, so sending the same item again can update the copy on the other side (migration 0092). | FK `user_id`; indexed on `(user_id, connector_id, content_kind, item_id)`. `content_kind` ∈ map/token/audio/handout/character and `item_id` the item's id (a soft reference). `address` and `targets` (canonical JSON of the targets picked, such as a campaign there) say where it went; `remote_id` is what the service called the result, when the connector keeps one. Deleted with the user, never moved by a guest merge, and deleted with the add-on. |

### Share links - [`backend/models/share_links.py`](../backend/models/share_links.py)

| Table | Purpose | Key columns / constraints |
| --- | --- | --- |
| `share_links` | A public, revocable URL for one library item or character picture (issue #541). | `token_hash` unique + indexed and `token_sealed`, both NOT NULL (made so by migration 0055; 0047 had to add them nullable), stored like the feed tokens on `users`: the token itself is never in the database, and the creator can still copy the link again. FK `user_id` (indexed) - the creator; the link serves only while they may share and can read the item. `(resource_type, resource_id)` indexed - a soft reference to a `books`/`generic_maps`/`tokens`/`audio`/`models_3d` row, by `resource_type` ∈ book/map/token/audio/model, or for a picture to a `characters` row (`portrait`), a `campaign_members` row (`member_token`) or a `campaigns` row (`owner_token`). `filename` is what the direct URL ends in, with the served extension. `password_hash` (bcrypt) nullable. `variant`/`variant_options` (both nullable) make the link serve a derived form of the item: `variant = "otfbm"` serves a map resized as an OTFBM background at `variant_options.cell` px per cell (issue #551). `expires_at`/`revoked_at` nullable; whether a link works is decided per request, never stored. `use_count`/`last_used_at` count `GET`s. |

### Full-text search (not ORM tables)

Both are created by migration 0059 ([`0059_book_pages.py`](../backend/migrations/versions/0059_book_pages.py)) with raw SQL, and read and written with raw SQL rather than through models. On PostgreSQL they look different - see [PostgreSQL differences](#postgresql-differences).

| Table | Purpose | Notes |
| --- | --- | --- |
| `book_pages` | The indexed text of every book page. | `id INTEGER PRIMARY KEY` (the FTS rowid), `book_id` (NOT NULL, a soft reference to `books.id`), `page_number` (NOT NULL), `content` (NOT NULL). Index `ix_book_pages_book_page` on `(book_id, page_number)` serves the reader's page text, per-book deletes and the duplicate finder's sample, so none of them reads the whole table. Populated by the indexer and the OCR worker, which write only here. |
| `book_search` | FTS5 index over `book_pages.content` for page search. | `fts5(content, content='book_pages', content_rowid='id', tokenize='porter unicode61')` - an external-content table that keeps no copy of the text. The triggers `book_pages_ai`/`_ad`/`_au` keep it in step with `book_pages`, so it is never written directly. Search matches on `book_search` and joins `book_pages` on `book_pages.id = book_search.rowid` for the book and page; `snippet()`/`highlight()` read the text through the content table. Before 0059 it held `book_id`/`page_number`/`content` itself with `book_id UNINDEXED`, so any lookup by book scanned it whole; 0059 converts an existing table in place (keeping rowids, resumable if interrupted) and flags a one-time startup `VACUUM` to return the old table's space. |

## PostgreSQL differences

A PostgreSQL database (`DATABASE_URL`) is not built by replaying the Alembic history, whose
early revisions are SQLite-specific. `init_db` creates it from the models
(`Base.metadata.create_all`), then [`backend/models/postgres.py`](../backend/models/postgres.py)
adds what the models cannot declare, and the database is stamped at head. Every revision from
then on must run on both databases; `alembic check` runs against both in CI.

- **Page search.** `book_pages` gains `search`, a generated `tsvector`
  (`to_tsvector('grimoire', translate(left(content, 250000), '<&', '  '))`) with a GIN index
  `ix_book_pages_search`; its `id` is a `BIGINT` identity. `<` and `&` become spaces first
  because PostgreSQL's parser drops anything it takes for an XML tag (`<goblin king>`) or
  entity (`&amp;`), where FTS5 indexes the words; search terms get the same treatment. There is no `book_search` table and no triggers. The
  `grimoire` text search configuration is Snowball English with no stopwords, after the
  `unaccent` dictionary, so it matches the FTS5 `porter unicode61` tokenizer's behaviour.
  `content_search` is an ordinary table with the same generated column over `name` and
  `body`, indexed on `pack_row` and `(schema_id, content_type)`.
- **Strings.** `String(n)` is created as an unbounded `VARCHAR`: SQLite never enforced the
  lengths, so libraries hold longer values, and PostgreSQL must accept the same data.
- **Collation.** `folder_path`, `sort_name` and `sort_title` use the `"C"` collation, so they
  compare by code point as on SQLite - the folder ranges, the tag-count bisect and the natural
  sort keys depend on it.
- **Sizes.** `file_size` and `campaign_files.size_bytes` are `BIGINT` (a SQLite `INTEGER` is
  already 64-bit).
- **Text.** NUL characters are stripped from every string sent to PostgreSQL, which cannot
  store them; SQLite can.
- The case-insensitive username index and the default lookup rows (migrations 0004 and 0006
  on SQLite) are created by the same setup step.

## Cascades and deletes

Cascade behavior lives in the SQLAlchemy relationships, not in database-level
`ON DELETE` clauses. Deleting a `Campaign` cascades (`all, delete-orphan`) to its members,
resources, session notes, schedule, availability, wiki pages, categories, and files.
Deleting a `GameSystem` cascades to its books. Deleting a `SessionNote` cascades to its
player notes and GM note; deleting a `WikiPage`/`CampaignResource` cascades to its shares.
Other relationships (e.g. `users` → `bookmarks`) have **no** cascade, so those rows must be
cleaned up explicitly. That cleanup is centralised in
[`backend/services/library_fs/references.py`](../backend/services/library_fs/references.py):
`purge_references()` removes the `book_pages` rows (and, through its trigger, their search
index entries), bookmarks, favorites, resource tags, and campaign resources that point at
a deleted record. Nothing in the schema does this — the polymorphic references carry no FK at all, and `bookmarks.book_id` has one with no
`ondelete`, so deleting a bookmarked book used to raise `IntegrityError` rather than
cascade. Campaign resources are deleted one row at a time through the ORM, because
`CampaignResourceShare` cascades off the relationship rather than a DB constraint.

Deleting a record that has **variants** promotes them to standalone entries rather than
leaving them pointing at a row that no longer exists. A variant is a real file that still
exists on disk, so orphaning it into permanent invisibility would be silent data loss; the
delete endpoint requires the caller to say which variant inherits the others, or to promote
them all.
