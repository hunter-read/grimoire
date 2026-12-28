# Users and permissions

Roles, pre-seeded accounts, and how to keep a book, system, or whole category out of your
players' hands.

---

## User roles

| Role | What they can do |
|---|---|
| `admin` | Everything - user management, app settings, metadata editing, rescan |
| `gm` | Read everything except admin-only content, edit metadata, create GM campaigns |
| `player` | Read-only access, personal campaigns, session notes |
| `guest` | Code-only account scoped to a single campaign. No access to the library, maps, tokens, audio, or search. See [Guest invites](campaigns.md#guest-invites). |

Create additional accounts in **Settings → People** after logging in as admin.

Running one campaign doesn't take a `gm` account: a campaign's owner can make any
of its players a GM of that campaign alone. See
[Several GMs](campaigns.md#several-gms).

---

## Restricting books

By default every user can see every book. If you would rather keep the adventure
module your players are currently inside out of their hands, books, systems,
folders and whole categories can be restricted to a minimum role.

There are three restriction levels:

| Level | Who can see it |
|---|---|
| **Everyone** | No restriction. The default. |
| **GMs and admins only** | Hidden from players and guests. |
| **Admins only** | Hidden from GMs as well. |

Restricted content is **hidden**, not locked - it disappears from the library,
search, system pages, downloads, favourites, and the OPDS feed. A title and cover
are themselves the spoiler, so a padlock nobody can open would defeat the point.

### Where restrictions can be set

Restrictions resolve most-specific-first, so a narrower setting always wins:

```
book  →  system  →  category default  →  everyone
```

- **A single book** - in the book editor, or for many at once through bulk edit.
  A book set to *Inherit* takes its system's or category's setting; a book set
  explicitly to *Everyone* stays visible even inside a restricted system, which is
  how a free player's guide can sit in an otherwise admin-only adventure line.
- **A whole system** - in the system editor. Restricting a system hides the system
  itself along with every book in it that has no setting of its own. A container's
  level does not apply to the systems inside it: restrict each one you want hidden.
  Someone who can see a system but not its container sees it at the top level of the
  library, with the container's name left out of it and its books' paths.
- **A whole category** - in **Settings → Access & sharing → Category Restrictions**.
  This is the library-wide default for that category. Core rulebooks and character
  sheets cannot be restricted: everyone at the table needs those by definition.
- **A folder** - in **Settings → Access & sharing → Folder Restrictions**. Pick any
  folder inside `books/` or `armory/` and every book beneath it is restricted, at any
  depth. This is how to keep a GM's guide from players when it sits with a system's
  core books: put it in a folder such as `books/D&D 5e/Core/GM/` and restrict that
  folder. A folder only ever *adds* a restriction - its books get the stricter of the
  folder's level and their system's or category's - so the one way to open a book
  inside a restricted folder is to set that book to *Everyone*. Folder restrictions
  are stored in Grimoire, not in the library, so they work on a read-only library.
  They follow the folder when it is renamed or moved in the [file manager](file-management.md);
  a folder renamed outside Grimoire loses its restriction, and the setting shows it as
  *Folder not found*.

Only admins can change any of these, including in bulk edit.

### Granting one GM access

A locked-down library still needs the GM running the campaign to reach their own
material. In **Settings → People**, expand a GM's row and use **Library access
grants** to give that person access to a specific system or book without lowering
the restriction for anyone else.

Grants are only available for GMs. Admins already see everything, and players and
guests are exactly who the restrictions exist to exclude, so they cannot be
granted past one. A grant is removed automatically if the user stops being a GM.

### Restricted books in campaigns

A restricted book can still be linked into a campaign - the GM needs it - but it is
always forced to **GM-only** visibility there, and cannot be made public or private
to the players. If you restrict a book, system or folder that was already shared, its
existing shares are demoted to GM-only for you.

### Maps, tokens and audio from book folders

With [book-folder media in the galleries](library-structure.md#maps-tokens-and-audio-kept-with-your-books)
turned on, a map, token or track read from a folder under `books/` or `armory/` answers
to the same restrictions as the shelf it sits on. A map image that is also a book follows
that book exactly, its own level included; a track or video, which the shelf does not
list, follows its system, category and any folder rule. A map or token image whose
file has gone missing and that no book holds any more - most often a book that was moved
elsewhere - is shown to admins only until a cleanup removes it. Hidden items drop out of the
galleries, favourites, tag pages and counts, their pages answer "not found", and linking
one into a campaign makes it GM-only. Files in `maps/`, `tokens/` and `audio/` themselves
are not affected.

---

## Seeing who has been active

The users list under **Settings → People** has a **Last active** column - "12 minutes
ago", "2 months ago", or "Never" for an account that has not signed in. It fades as it
ages, so people who have drifted away stand out. Hover it for the exact times, or
expand the user for when they last signed in and were last active.

Activity is recorded when someone signs in, each time their session refreshes, and
whenever one of their API keys is used - at most every 5 minutes. A signed-in browser
refreshes every `ACCESS_TOKEN_EXPIRE_MINUTES` (30 by default), so "last active" can trail
what someone is actually doing by up to that long.

**View in logs** on an expanded user opens **Settings → Logs** narrowed to the lines
their requests produced, starting with each sign-in. The user picker in the Logs
toolbar does the same for anyone, and the name shown on a log line narrows to that
person when clicked. Lines from the server itself - start-up, library scans, scheduled
jobs - belong to no user. The log is kept in memory, so it starts over when Grimoire
restarts.

---

## Pre-seeding users

Use this when a new instance will be reachable from the internet as soon as it starts: the accounts exist before anyone can open the page. See [Set up before you expose it](security.md#set-up-before-you-expose-it).

Drop a `users.json` file into your data directory before first start and Grimoire will create those accounts automatically. Afterwards the file is replaced by `users.json.imported`, a record of what was imported, and is never processed again. Each created account is recorded by its `username`, `role`, `denyExplicit` and the hash its password was stored as; each skipped entry only as `{"skipped": "<why>"}`, with its `username` when that is text. Nothing else from the file is copied over, so no plaintext password is left on disk.

### Format

```json
[
  {
    "username": "admin",
    "password": "a-long-passphrase-you-chose",
    "role": "admin"
  },
  {
    "username": "gm",
    "password": "$bcrypt-sha256$v=2,t=2b,r=12$...",
    "role": "gm"
  },
  {
    "username": "alice",
    "password": "another-long-passphrase",
    "role": "player",
    "denyExplicit": true
  }
]
```

| Field | Required | Description |
|---|---|---|
| `username` | Yes | Login username - held to the same rules as a name chosen in the app: 2 to 100 characters after trimming, no control characters or invisible ones such as a zero-width space |
| `password` | Yes | Plaintext password **or** a pre-hashed `$bcrypt-sha256$` string |
| `role` | No | `admin`, `gm`, or `player` - defaults to `player` if missing |
| `denyExplicit` | No | `true` to turn explicit content off for this user, locked so they can't turn it back on themselves - defaults to `false` |

**Rules:**
- At least one entry must have `"role": "admin"` - the file is rejected otherwise.
- Plaintext passwords follow the same [password rules](security.md) as any new password: at least `PASSWORD_MIN_LENGTH` characters (12 by default) and not a commonly used one. An entry that fails is skipped with a line in the log. If no admin entry passes, nothing is imported and the file is left in place to fix. Pre-hashed passwords are taken as they are, unless the hash is incomplete (such as the example file's `$bcrypt-sha256$v=2,t=2b,r=12$...`) or one that has appeared in the example file. An account that already holds that hash can't sign in with a password until an admin sets a new one (sessions and API keys it already has keep working), and is named in the log at start-up.
- An entry that isn't an object, has a field of the wrong type (a number for `username` or `password`, say), lacks a username or password, or has a username the rules above refuse is skipped with a line in the log naming its position in the file. If no admin entry can be seeded, nothing is imported and the file is left in place to fix.
- Entries whose username already exists in the database are skipped.
- On parse or validation errors the file is left untouched so you can fix and restart. A seed that fails for any other reason is logged and the server starts without it; the file stays and is tried again on the next start. If the accounts were created but the file couldn't be moved aside (a data directory Grimoire can't write to, say), the log says so: `users.json` still holds any plaintext passwords written in it, so remove it by hand.

### Generating a pre-hashed password

Pre-hashing lets you avoid storing plaintext passwords in the JSON file. Grimoire uses the `bcrypt_sha256` scheme (the same format passlib writes, so a hash from passlib works too). To make one with a running Grimoire container:

```bash
docker exec <container_name> python3 -c "from backend.password_hash import hash_password; print(hash_password('yourpassword'))"
```

Copy the output (starts with `$bcrypt-sha256$`) into the `password` field.

### Docker example

```bash
# Place users.json in your data volume before starting
cp users.json.example /path/to/data/users.json
# Replace every "changeme" with a real password, and the gm entry's
# "$bcrypt-sha256$v=2,t=2b,r=12$..." with a hash you generated (see above),
# or delete the entries you don't want. The example's placeholders are
# refused on purpose, so an unedited copy imports nothing. Then:
docker compose up -d
```

---

## See also

- [OpenID Connect](oidc.md) - delegating sign-in, and mapping roles from IdP groups
- [Security hardening](security.md) - sessions, revocation, and rate limiting
- [Campaigns](campaigns.md) - guest invites and per-user campaign access
