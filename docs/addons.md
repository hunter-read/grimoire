# Community add-ons

Add-ons are installable extensions, authored and maintained separately from
Grimoire in the [`grimoire-codex/community-add-ons`](https://github.com/grimoire-codex/community-add-ons)
repo. There are two kinds:

- **Metadata scrapers** look a game system or a book up on an external source
  and offer to fill in its details.
- **Character importers** read a character built in another tool - a Forge
  Steel hero, a Pathbuilder export - and build it on one of Grimoire's
  [character sheets](characters.md#importing-from-other-tools).

Keeping definitions out of this repo means a source that changes its layout can
be fixed by a community PR, not a Grimoire release.

[Grimoire Codex DB](codex.md), the community catalogue, is not an add-on: it is
built in and needs no install. Once `GRIMOIRE_CODEX_DB_API_TOKEN` is set, it appears first in
**Fetch metadata** alongside any add-ons you install.

Books also get **File metadata**, built in too: it reads what the file carries
inside itself. It needs no network and is listed last, after any add-ons.

- **PDF** - title, author, subject (as the description), keywords (as tags),
  creation date and language. The ISBN comes from a custom `ISBN` info key, the
  XMP packet (`prism:isbn`, or a `dc:identifier` written as `urn:isbn:…`), or an
  "ISBN …" typed into the subject or keywords.
- **EPUB** - the book's own OPF package: title, authors, description, publisher,
  ISBN, subjects, language and date.
- **Comics** (CBZ, CBR, CB7, CBT) - `ComicInfo.xml`: title (or "Series #Number"
  when there is none), writer, artists, summary, publisher, genres, tags, web
  links, language, date, and an ISBN from `GTIN`.

Exporter noise such as a "Microsoft Word - draft.docx" title or an
"Administrator" author is skipped rather than offered, and every ISBN must pass
its check digit. Like every source it only proposes: you review the diff before
anything is applied. Text files have nothing it can read.

## Using them

**Settings → Add-ons** (admin only). Add-ons are grouped by what they do, under
collapsible category headings - **Metadata scrapers** and **Character
importers** - and future kinds (VTT integrations) get their own heading
alongside them.

1. **Refresh** fetches the index from the configured URL (defaults to the
   community repo).
2. **Install** the add-ons you want. They land in `DATA_PATH/add-ons/<id>/`.
3. Open a game system or a book → **Edit** → **Fetch metadata** (in the reader,
   a book's details panel → pencil → **Fetch metadata**), or for an importer,
   **Characters → Import a character**.

Each scraper declares a `target` - `game-system` or `book` - and only appears in
the editor for that kind of thing. An importer's target is `character`; once
installed it is available to every account, guests included, since an import
only ever creates a character in the importing user's own account.

Pick a source, confirm the match, then review a per-field diff and tick what you
want. Fields your system already has are **not** pre-selected, so a fetch never
quietly overwrites your own work. Applying is an ordinary `PATCH` of just the
fields you chose.

Links are the exception to "replace": `urls` merges rather than overwriting, so
fetching adds the source's own page to whatever links you already had instead of
clearing them.

**Already know which one?** Where a source supports it, the dialog offers
*"Know the exact one? Paste a link or ID"* - paste the item's page URL from the
source (or just its ID) and it goes straight to the review step, no searching.
That is the quickest route for a big catalogue like DriveThruRPG, where a title
search returns many near-misses.

**Bulk edit** runs the same dialog as a loop over the selection (issue #466).
The **Fetch metadata** button sits in the modal's fixed footer (shortcut **F**). The
dialog searches each item's name on arrival and keeps the last-used source. It
focuses the first match and then the apply button, so Enter, Enter handles an
item. The dialog shows the modal's own item navigation bar (the shared
`ItemCarouselNav`, where the right chevron skips), and together with **Apply &
next** it moves through the selection without closing the dialog. Each item's search (source, query, results, last pick) is
kept for the session, so going back shows the earlier matches without asking
the source again. Fields an earlier fetch wrote to the item, and which still
hold those values, are pre-ticked even when they show as `differs`, so a
wrong look-alike can be corrected in one step. Fetched fields are PATCHed as they are applied, so the modal treats them
as saved: they are not resent by **Save all**, they do not trigger the
unsaved-changes prompt, and they are passed to `onSaved` however the modal
closes.

To run a private or in-development add-on, drop its directory into
`DATA_PATH/add-ons/<id>/` and restart - no index required. To share private
add-ons, sheets or content packs with a whole table, use a
[private source](#private-sources) instead.

## Keeping them current

Definitions are expected to change - that is the point of keeping them outside
Grimoire. When a source alters its layout, the fix ships as a new version of the
add-on, and installed copies need to pick it up.

Installed add-ons whose index version is newer are badged with the available
version and get an **Update** button; **Update all** applies every pending one
at once (refreshing the index first). Updating is the same download-and-verify
path as installing, so the checksum is still enforced.

Two deliberate behaviours:

- **Versions compare as semver**, not as strings - `1.10.0` is newer than
  `1.9.0`, and republishing an older version is never offered as an update.
- **A changed script drops back to unapproved.** Consent was given to specific
  code; if the code changed - by an update or an edit on disk - or the update
  lets it read different environment variables (`script.env`), Grimoire asks
  again before running it. `Update all` is no exception. An update that leaves
  both alone stays approved.
- **An update that needs a newer Grimoire is held back.** A version whose
  `grimoire_min_version` is above the running build is not offered as an
  update, and installing it directly is refused with a message naming the
  version it needs. Update Grimoire, and the update appears.

An update that fails for any other reason - a download error, or a definition
this build cannot load - leaves the installed version in place and working.

An add-on you placed by hand never reports an update, even when an index offers
one with the same id - that is a different add-on, not a newer version of yours.
Update it the way you installed it. One installed from an index updates from that
index while it is configured; if you have removed it, from the first index that
has the add-on.

A folder in `DATA_PATH/add-ons/` whose definition will not load is skipped and
left out of the add-ons list, and the log warns about it once - again only after
the file changes. Note templates are not add-ons, even though the community
repository keeps them beside the add-ons: one copied into `add-ons/` is skipped
with a message saying so. Delete the folder and download the template from the
campaign wiki's **Templates** button instead ([wiki templates](wiki-templates.md)).

## Private sources

A source can be a private repository - licensed or non-SRD content packs for one
table, say. Give it an access token and Grimoire browses, installs and updates
from it like any public catalogue, update badges and **Update all** included.

1. Add the source's index URL under **Settings → Add-ons → Add-on Sources**.
2. Click the key beside it, paste the token, and **Save token**. The source is
   marked **Private**.

The token covers everything that source serves: its add-on index and the
manifests and scripts it lists, and the sheet, content-pack, theme, note
template and GM screen preset catalogues derived from it, with their files.

**Where the token goes.** Only to URLs *inside that source*: the same scheme,
host and port, under the source's directory. That directory is the one holding
the index, or its parent when the index sits in `themes/`, `templates/`,
`character-sheets/`, `content-packs/` or `gm-screens/`. So a private repo on
`raw.githubusercontent.com` does not hand its token to the public community
repo on the same host. The check runs again on every redirect, and a redirect
that leaves the source drops the token. A scraper's requests to the site it
reads never carry one.

**How it is sent.** As `Authorization: Bearer <token>` by default. A token that
already names its scheme (`token abc123`, `Basic ...`) is sent as typed, and
another header name - GitLab's `PRIVATE-TOKEN`, say - carries the bare token.

**How it is kept.** Encrypted under `SECRET_KEY`, like the OIDC client secret,
so a database backup alone does not carry it. The API never returns it: the
dialog can replace or remove a token, not show it. Changing `SECRET_KEY` makes a
stored token unreadable; the source is then marked **Token needs entering
again**. Removing a source deletes its token. Saving or removing a token clears
the cached responses, so a catalogue fetched with the old token (or without
one) is fetched again.

**Pinning it on the server.** `ADDON_INDEX_CREDENTIALS` holds a JSON object
mapping an index URL to a token, or to `{"token": ..., "header": ...}`. A pinned
token wins over one saved in the app, and the dialog shows it read-only:

```bash
ADDON_INDEX_CREDENTIALS='{"https://raw.githubusercontent.com/our-table/packs/main/index.json": "github_pat_..."}'
```

### GitHub

Use the repository's raw URL, for example
`https://raw.githubusercontent.com/our-table/packs/main/index.json`, with a
[fine-grained personal access token](https://github.com/settings/personal-access-tokens/new):
under **Repository access** choose **Only select repositories** and pick the
one repository, and under **Repository permissions** give **Contents** read-only
access. Nothing else is needed. Fine-grained tokens usually expire, so note
when yours does and replace it before then.

### Gitea and Forgejo

Point at the API's raw endpoint, which serves the repository's default branch:
`https://git.example.org/api/v1/repos/our-table/packs/raw/index.json`. Create
a token under **Settings → Applications** with read access to repositories, and
paste it as is - Gitea accepts the default `Bearer` header.

### Other hosts

Any host that serves the repository's files at stable URLs, relative to the
index, works. If it wants the token under another header, set **Header** in the
dialog to that name.

## Included sources

| Add-on | Target | Source | Fills in |
| --- | --- | --- | --- |
| TTRPG Wiki | game system | [ttrpgwiki.com](https://ttrpgwiki.com) | description, publisher, year, licence, system family, edition, genres, dice, tags, links |
| DriveThruRPG | book | [drivethrurpg.com](https://www.drivethrurpg.com) | title, description, authors, artists, publisher, genres, ISBN, product code, year, links |

| Importer | Reads | Builds on |
| --- | --- | --- |
| Forge Steel | `.ds-hero` hero files | the `draw-steel` sheet |
| Pathbuilder 2e | Export JSON, saved as a file | the `pathfinder-2e` sheet |
| D&D Beyond | A publicly shared character's link, or its JSON (script) | the `dnd-5e-2024` sheet |
| DiceCloud v1 | A character's link - a private one with your API key - or its API JSON (script) | the `dnd-5e-2024` sheet |

**A note on DriveThruRPG:** its web storefront is behind a Cloudflare bot
challenge, so the scraper does not touch it. It uses the OneBookShelf JSON API
at `api.drivethrurpg.com`, which is unauthenticated and publishes an OpenAPI
spec - more reliable than HTML scraping and lighter on their servers. The links
it writes carry no affiliate code.

## Add-ons that run code

Most add-ons are declarative YAML - Grimoire interprets them itself and no
third-party code ever executes. Some sources need more, so an add-on may ship a
Python script.

Grimoire will not run one unless **both** are true:

1. **Allow add-on scripts** is enabled (off by default).
2. That add-on was approved when you installed it, via a dialog naming the
   script, its SHA-256 and the environment variables it may read.

Grimoire removes anything that looks like a credential from a script's
environment - a name containing `SECRET`, `TOKEN`, `PASSWORD`, `CREDENTIAL` or
`_KEY`, and any URL with a password in it. A script that needs a secret of its own,
a source's API token say, names it in its manifest's `script.env`, and that
variable is let through: set it on the Grimoire container and the script finds
it. Grimoire's own settings are never let through, whatever a manifest asks for:
`SECRET_KEY`, `DATABASE_URL`, `VALKEY_URL`, and everything starting `GRIMOIRE_`,
`OIDC_` or `ADDON_`.

The approval dialog lists the names when the add-on's source does (its index
entry's `script_env`; an install whose manifest disagrees with that list is
refused), and an installed add-on's card shows them. Approval covers the names as well as
the script: a manifest edited to read different ones waits for approval again.

When one does run, it executes in a short-lived **subprocess** with a timeout,
no database handle, and no access to Grimoire internals - so a crash, hang, or
memory blow-up takes down only that subprocess. Approving records the script's
SHA-256 and its `script.env` names, and Grimoire checks both before every run: an
update that changes either, or an edit on disk, requires fresh consent. An
add-on you placed by hand is approved with `PATCH /api/addons/:id`
(`script_approved: true`), which records the script as it is at that moment.

This is process isolation, not a sandbox: a script runs as the server user, so it
can reach the network and read and write whatever that user can - Grimoire's
database and data directory included, and the server process's own environment
through `/proc`. Removing credentials from the script's environment keeps them
from being handed to it, but is no barrier to a script that goes looking. Approving a script gives it as much power
as an admin account. Treat installing one as running a program someone sent you. That is exactly why add-ons live in a public repo -
the code is there to be read before you trust it.

Downloads are checked against the SHA-256 in the index and refused on mismatch,
and an entry with no SHA-256 for its manifest or script is refused outright. Each
file is fetched from the index's own host, over the same scheme as the index: an
entry whose `path` is a full URL, or resolves to another host, is refused.

## Writing one

See [`docs/format.md`](https://github.com/grimoire-codex/community-add-ons/blob/main/docs/format.md)
in the add-ons repo for the authoring reference, and
[`docs/scripts.md`](https://github.com/grimoire-codex/community-add-ons/blob/main/docs/scripts.md)
for the script contract.

To test locally without publishing, serve the repo (`python3 -m http.server 8000`)
and point the index URL at `http://localhost:8000/index.json`.

### Crediting yourself

A manifest may set an optional `author` - your GitHub username, or any display
name - and Grimoire shows it as a "by <author>" byline on the add-on in
**Settings → Add-ons**, both for installed add-ons and for ones still listed in
the catalogue. The same field works the same way on
[themes](themes.md) and [wiki note templates](wiki-templates.md).

It is separate from `attribution`, which credits the **upstream source** an
add-on scrapes and appears next to the fetched metadata rather than on the
add-on itself. One add-on commonly carries both, naming two different parties.

If what you put there is a **GitHub username**, Grimoire links it to your
profile: `hunter-read` gets a small GitHub icon next to the byline pointing at
`https://github.com/hunter-read`. A leading `@` is fine (`@hunter-read`), and so
is pasting the full profile URL. Anything that is not a username - a display
name like `Jane Doe` - is still credited, just without the icon.

Omit `author` entirely to stay anonymous.

Grimoire *derives* that link from the username rather than letting the manifest
supply a URL, and the name itself is always plain text - only the icon is
clickable. So the byline can only ever point at a GitHub profile, never at an
arbitrary destination. To link somewhere else, use `homepage`.

## How it works

`backend/addons/` (see [`architecture.md`](architecture.md)):

| Module | Role |
| --- | --- |
| `manifest.py` | Pydantic models - the Python twin of the repo's JSON Schema |
| `registry.py` | Discovery, loading, install state, enable/approval checks |
| `install.py` | Index refresh, download + integrity verification, install/remove |
| `fetch.py` | HTTP with shared limits and an on-disk response cache |
| `hosts.py` | Whether a host is on a public address, and the transport a declarative definition's own requests are sent through |
| `interpreter.py` | The declarative engine: records → ranked search → mapped fields, plus pasted-URL identity extraction |
| `transforms.py` | Closed table of named value transforms |
| `scripts.py` | Subprocess runner for script-backed add-ons |
| `service.py` | Resolves YAML vs. script; answers search/fetch |
| `diff.py` | Compares fetched values against a system's current ones |
| `jsonpath.py` | The closed JSONPath subset importers read exports with |
| `importer_manifest.py` | Pydantic models for an importer's `importer` block |
| `importer.py` | The importer engine: recognise a file or link, map it to per-field values |

The importer engine stops at "these values for these fields". Turning them into
a character - collapsing values by field type, matching names against installed
content, coercing against the sheet - is `services/characters/importing.py`,
shared by declarative and script-backed importers alike. The handlers are in
`routers/characters/importers.py`.

### Character importers

An importer's `importer` block names the sheet it builds on, how to recognise
its input - file `extensions`, `detect` paths that must hold, and/or a `url`
pattern - and a mapping from each sheet field to [JSONPath](https://github.com/grimoire-codex/community-add-ons/blob/main/docs/character-importers.md#paths)
into the export. The path language is a closed subset (members, indexes,
wildcards, recursive descent, filters) parsed into steps once; like the
scraper transforms, there is nothing a definition can write that reaches
`eval`. Every path is compiled when the manifest loads, so a typo fails at
install.

A pasted link never makes Grimoire request that link. The importer's `pattern`
pulls an id out of it, and Grimoire requests only the importer's own `fetch`
URL with that id filled in - so a link cannot point the server somewhere the
definition did not name. The response is never cached, since it is one
person's character. A portrait is accepted only as a `data:image/...` URL
inside the export, for the same reason: fetching an image URL found in an
uploaded file would let the file aim the server at any address.

**Who installs what.** An importer that reads uploaded files with YAML - no
script, no `url` - makes no network request and runs no code, so it can do
nothing a pasted character sheet could not. Any user may install one of those
for their own account from the import dialog; it is stored per user in the
`user_importers` table (see `addons/user_importers.py`) rather than under
`DATA_PATH/add-ons/`, from the same index and through the same digest check.
The rule is `AddonManifest.user_installable`, and it is applied to the manifest
actually downloaded and again each time a stored one is loaded - the index's
`user_installable` flag only decides what is offered. Link and script
importers stay here, admin-only. A server-wide copy wins over a user's own.
`DISABLE_EXTERNAL_ADD_ON_INSTALL` stops per-user installs too.

A script-backed importer may declare `inputs` - an API key for a private
character - which the import dialog shows. The answers ride in that import's
request to the script (through multiprocessing's pipe, not the child's command
line) and are never stored or logged; only the keys the importer declared for
that kind of import are passed. A script asks for one it needs by returning
`needs_input`, which the endpoint turns into a 400 the dialog acts on.

A manifest declares a source URL, how to find records in the response, how to
rank them against a query, and how to map source fields onto Grimoire's. The
interpreter is deliberately **not** an expression language: a definition can only
name transforms that already exist, and can only write to a per-target allowlist
of fields - a book scraper may set `isbn`, a system scraper may not. There is no
`eval` anywhere in the YAML path.

Two source shapes are supported:

- **Catalogue** - one URL serving every record, fetched once and cached for the
  manifest's `cache_ttl`. Typically one fetch a day serves every lookup, and a
  warm cache keeps things working through a source outage. (TTRPG Wiki.)
- **Search** - a URL containing `{query}`, answering per search. When results are
  trimmed summaries, an optional `detail` block names a per-item endpoint, and
  the field mapping runs against that fuller response. (DriveThruRPG.)

A declarative definition's own requests - its `source` and `detail` URLs, and
an importer's `fetch` URL - go only to public addresses. A host that resolves
to a loopback, private, link-local or other non-public address is refused, and
so is a redirect to one. When an `HTTP(S)_PROXY` applies to a request, the
proxy looks the name up, so only a host written as an IP address is checked.
The index, and the files and catalogues it lists, may be on a local mirror.

Install state lives in the generic `app_settings` table under `addons.*` keys.
No new tables, no migration.

### Connectors

A connector (`kind: connector`) sends Grimoire content to another service
rather than reading metadata in - see [Sending to other services](connectors.md).
Its `connector` block describes the service's address, the header its key goes
in, a request that checks a key, what a user picks to send into, and the
requests that send each kind of item (`map`, `token`, `audio`, `handout`,
`character`). Paths and bodies are templates over the item, the user's choices
and earlier responses; there is no expression language, and every placeholder
is checked when the manifest loads.

A connector cannot have a script. Grimoire makes every request itself and adds
the user's key on the way out, so the definition never sees it, and it only ever
reaches the address the user saved the key for. The format is in
[Writing a connector](connectors.md#writing-a-connector).

## Settings reference

| Key | Default | Meaning |
| --- | --- | --- |
| `addons.index_url` | the community repo's `index.json` | Where **Refresh** fetches from. Must be `https://`, except on `localhost` or a private network address: the index carries each download's checksum, which proves nothing if the index itself travelled over plain HTTP |
| `addons.allow_scripts` | `false` | Global switch for executing add-on scripts |
| `addons.installed` | `{}` | Per-add-on state (version, digests, approval, enabled) |
| `addons.index_cache` | `{}` | Last fetched index |
| `addons.index_credentials` | `{}` | [Private sources'](#private-sources) tokens, keyed by index URL: the header name plus the token sealed under `SECRET_KEY` |

These are read and written directly rather than through `/api/settings`, which
enumerates its fields explicitly.

### Turning installs off

`DISABLE_EXTERNAL_ADD_ON_INSTALL=true` stops Grimoire fetching anything from a
community repository - add-ons, [note templates](wiki-templates.md), and
[themes](themes.md) alike. Refreshing the index and installing both refuse, and
no outbound request is made.

It gates *installing*, not the scraping an installed add-on does: a server that
already has its add-ons has chosen to talk to their sources. Uninstalling,
enabling, and running what is already there keep working.
