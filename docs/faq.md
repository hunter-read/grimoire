# Frequently Asked Questions

## Do you collect telemetry data?

No.

Grimoire is self-hosted, you own your data, and it stays on your server. Sending any of
it to an external service without a user directly doing so goes against the ethos of the
project. Grimoire can pull data from external sources, but server owners can disable that
behavior entirely if they'd prefer a fully isolated instance.

This is a deliberate tradeoff. Without telemetry I don't receive crash and error reports,
feature usage statistics, performance metrics, or version adoption data - the kinds of
signals most developers rely on to catch bugs early and decide what to work on next. That
means I depend on you: if something breaks or feels rough, please open an issue on GitHub
or drop a note in the Discord. A good bug report is worth more to me than any analytics
dashboard.

---

## Grimoire won't start and the log mentions `SECRET_KEY`

You'll see something like this on startup:

```
SECRET_KEY is set to 'change-me', a placeholder published in Grimoire's own
documentation - anyone could forge admin sessions on this instance.
```

`SECRET_KEY` is the key Grimoire uses to sign login sessions. Because the example
compose files in this repo shipped placeholder values (`change-me`,
`replace-this-with-a-long-random-string`, the README's
`generate-with-openssl-rand-hex-32` before 1.6.0, and the old built-in default
`grimoire-dev-secret-change-in-production`), those exact strings are public
knowledge. Anyone who knows the key can mint a valid **admin** session for any
instance using it, so Grimoire now refuses to start on one instead of quietly
running with forgeable logins. The same goes for a fill-in line left unedited, such
as `<paste the generated value here>` - any value written in `<angle brackets>`.

**This most often hits people who copied an example compose file and never edited
the `SECRET_KEY` line** - the app started fine before, so nothing prompted them to
change it.

You have two ways to fix it:

**Option 1 - let Grimoire manage the key (easiest).** Delete the `SECRET_KEY` line
from your compose file entirely and restart. Grimoire generates a random key on
first boot and saves it to `secret_key` inside your data volume, reusing it on every
later start.

**Option 2 - set your own.** Generate a private random value and use it:

```bash
openssl rand -hex 32
```

```yaml
- SECRET_KEY=<paste the generated value here>
```

Set the key explicitly if you run **more than one replica** and they don't share a
`DATA_PATH` volume - each would otherwise generate its own key and reject the
others' sessions.

Either way, everyone gets logged out once when the signing key changes, which is
expected. Log back in with your usual username and password; accounts, library, and
settings are untouched.

---

## Since updating, renaming or moving a file says the library is read-only

Your library isn't read-only, and you don't need to add `:rw` to the mount. Since 1.9.1
Grimoire no longer runs as root inside the container - it switches to an ordinary user
before it starts (see [Which user Grimoire runs as](docker-install.md#which-user-grimoire-runs-as)).
Older versions said "mounted read-only" whenever a write was refused, so a folder that user
simply doesn't have permission to write to was reported the same way. Newer versions say
which it is, and name the folder and the user.

First, see which user Grimoire picked:

```bash
docker compose logs grimoire | grep grimoire-entrypoint
```

A line like `Running as uid 1000, gid 1000.` names it. Then compare with who owns your files,
on the host:

```bash
ls -ln /path/to/your/library
```

The third and fourth columns are the owner's uid and gid. Any of these fixes it:

**Option 1 - run as the owner of your files (recommended).** Set `PUID` and `PGID` to those
numbers and recreate the container (`docker compose up -d`):

```yaml
    environment:
      - PUID=1000   # the uid from ls -ln
      - PGID=1000   # the gid from ls -ln
```

On Unraid this is usually `PUID=99` and `PGID=100`. On Synology and UGreen it's often the
uid of your own NAS account, which `id` prints when run over SSH.

**Option 2 - give that user access on the host.** If you'd rather keep the user Grimoire
picked, make your library belong to it:

```bash
sudo chown -R 1000:1000 /path/to/your/library
```

On a NAS share that uses its own permissions (ACLs), grant that user read/write on the
shared folder in the NAS's control panel instead.

**Option 3 - run as root, as before.** `PUID=0` keeps Grimoire running as root. It works
everywhere, but gives up the protection running as an ordinary user adds.

A library that really is mounted `:ro` still says "mounted read-only". Remove the `:ro` from
the volume line if you want to manage files from Grimoire.

---

## Since updating, Grimoire won't start: `Permission denied: '/data/thumbnails'`

The log shows `grimoire-entrypoint: Running as uid 1000, gid 1000.` and then a
`PermissionError` on a folder under `/data`, after which the container restarts in a loop.
Grimoire switched to an ordinary user because a permission check said it could write to the
data folder, but the filesystem refused the actual write. Some NAS filesystems and network
shares enforce permissions the check can't see. Newer versions test the data folder with a
real write and stay root if it fails, so updating fixes the loop on its own.

To have Grimoire run as an ordinary user anyway (or to fix it on an older version), use the
same fixes as above, applied to your data folder:

- **Set `PUID`/`PGID`** to the owner of the host folder mounted at `/data` (`ls -ln` on its
  parent folder shows it).
- **Or give that user the folder:** `sudo chown -R 1000:1000 /path/to/grimoire/data`, or grant
  it read/write in the NAS's control panel for an ACL-managed share.
- **Or set `PUID=0`** to run as root, as before.

---

## I forgot my admin password. How do I reset it?

If you're locked out of your account, you can reset the password directly in the database by running a one-liner inside the running container:

```bash
docker exec <container_name> python3 -c "
from backend.password_hash import hash_password
import sqlite3
pwd = hash_password('<your_new_password>')
db = sqlite3.connect('/app/data/grimoire.db')
db.execute(\"UPDATE users SET hashed_password = ? WHERE username = ?\", (pwd, '<your_username>'))
db.commit()
db.close()
print('Done')
"
```

Replace `<container_name>`, `<your_new_password>`, and `<your_username>` with the correct values for your setup. The container name is typically `grimoire` unless you changed it in your compose file.

Alternatively, you can create a new admin account by [pre-seeding a users file](users-and-permissions.md#pre-seeding-users) and restarting the stack.

---

## The scanner finds no books after I reorganized my library.

Grimoire expects a specific folder structure inside your library volume mount. The scanner looks for a **`books/`** subfolder at the root of the mount:

```
/library/            ← volume mount target
  books/
    D&D 5e/
      Core Rules/
        Players Handbook.pdf
    Pathfinder/
      ...
  maps/              ← optional
  tokens/            ← optional
```

If your PDFs live directly under the mounted folder (e.g. `RPGs/<GameSystem>/...` without a `books/` subfolder), the scanner will find nothing.

**Fix** - mount your library folder as `/app/library/books` instead of `/app/library`:

```yaml
volumes:
 - /path/to/your/rpgs:/app/library/books:ro
 - ./grimoire/data:/app/data
```

This lets you keep your existing file structure on the host without adding an extra `books/` folder. After updating the compose file, restart the stack and trigger a rescan from the admin panel.

> **Note:** "Remove missing files" deletes database records for files that can't be found at their expected paths. If you moved files around on the host before the volume mount was correct, those records were removed. Re-mounting correctly and rescanning will re-add everything. Cleanup now refuses to run while the library folder is missing or empty, so a mount that isn't there at all can no longer wipe the library this way.
>
> Moving files *within* a correctly-mounted library is safe: a rescan matches them by content and keeps their tags, favorites, bookmarks, and reading progress rather than treating the move as a deletion. The caveat above applies to records already removed, which have nothing left to match against.

---

## My wargame books don't show up in the Armory

The Armory reads an `armory/` (or `armoury/`) folder **inside** the library, beside `books/` -
not a volume of its own. A separate mount such as `/path/to/wargames:/armory` is outside the
library, so the scan never sees it. Mount it under the library path instead:

```yaml
volumes:
 - /path/to/your/rpgs:/app/library
 - /path/to/your/wargames:/app/library/armory
```

Use whatever library path your container has (`LIBRARY_PATH`, `/app/library` by default) with
`/armory` on the end, then rescan. Each top-level folder in it is a game - see
[the armory](library-structure.md#the-armory---wargame-books).

---

## I replaced a PDF with a better copy, but Grimoire still shows the old one

Trigger a **Rescan**. Grimoire notices that the file's contents changed and rebuilds the page renders, cover, page count, and search text, keeping the book's tags, favorites, bookmarks, and reading progress.

If a single book is affected you can also use **Re-read from disk** on the book's detail page, which does the same work for just that file.

Older versions cached rendered pages under a key derived from the file's *path*, so a replacement at the same path kept serving the previous file's pages indefinitely. That is fixed - cache keys now include a hash of the file's contents - but a browser that loaded the stale pages beforehand may still hold them; a hard reload clears that.

---

## A library scan is stuck at "running" and Rescan does nothing

If the server process dies in the middle of a scan - the container is restarted or runs out of memory, say - the scan never gets to mark itself finished. Older versions then showed it as running indefinitely: every later rescan was refused as "already running", **Stop** appeared to do nothing, and only restarting the container (which starts a full scan) cleared it.

A running scan now records a heartbeat every 30 seconds. Once that heartbeat has been silent for five minutes the scan is treated as abandoned: press **Stop** and it is cleared at once, after which you can start a new scan normally. Rescans, scheduled scans, and maintenance jobs also stop waiting on it. A scan that is genuinely still working - even one spending a long time on a single scanned book - keeps its heartbeat going and is only ever asked to stop.

---

## Every restart starts a long library scan

Grimoire scans the library each time it starts, so files added while it was down show up. The scan only re-reads files whose size or modification time changed, so on most libraries it finishes quickly. Two things can still make it long:

- **A very large library**, or one on a slow network share, where even checking every file takes a while.
- **Queued work from earlier.** The startup scan also works through text recognition (OCR) of scanned books and previews of large models that an earlier scan left queued, and OCR of a big scanned collection can take hours.

Press **Stop** under Settings → Library → Scanning to end it. The scan stops at the next file or page, and queued OCR picks up where it left off on the next scan. Once it has stopped you can rescan a single folder.

If restarts are mostly for image updates or setting changes, set `STARTUP_SCAN=false` (see [Configuration](configuration.md)). Grimoire then starts without scanning. New files still appear as they arrive while the library is [watched for changes](file-management.md#watching-for-changes); without that they wait for a manual rescan or one set under Settings → Library → Scanning → Scheduled Rescan.

With more than one worker (`WORKERS=2`), set `VALKEY_URL` as well. **Stop** reaches the startup scan whichever worker runs it, but without Valkey each worker keeps its own scan progress, so the progress shown can jump between the two - see [Workers](performance.md#workers).

---

## The log keeps repeating "Scanning your library…" and a CPU core stays busy

That is the server restarting part-way through its startup scan, over and over: each restart starts the scan again and stops at the same point. Lines like `Child process [N] died` between the repeats mean uvicorn replaced a worker. Older versions could get stuck like this on a single heavy file - a large PDF or EPUB that took more than a few seconds to read or render, or an image or model big enough to run the container out of memory.

Grimoire now guards against it in three ways:

- PDF, EPUB and DjVu thumbnails and page counts are read in a separate helper process, so a slow document no longer freezes the server or gets a worker replaced. A file that takes longer than 30 seconds is left without a thumbnail, and the log says so.
- If a scan dies twice in a row while making the same file's thumbnail, later scans skip that thumbnail and log the file's path. Replace or repair the file and it is tried again.
- If three startup scans in a row die, Grimoire starts without scanning and logs an error saying so. Start a scan with **Rescan** under Settings → Library → Scanning when you are ready; startup tries again by itself after 30 minutes.

To find the file a scan stops on, set `LOG_LEVEL=debug` and restart: the last `Scanning map (...)` or `Scanning book (...)` line before it stops names it. Moving that file out of the library, or adding it to a [`.grimoireignore`](library-structure.md#ignoring-files-with-grimoireignore), lets the scan finish while you look at it.

---

## A folder is skipped by the scan, and the file manager shows `�` in its name

The folder's (or file's) name on disk is not valid UTF-8. This usually happens when the name was created on Windows in a legacy code page and copied to a share that stores names as raw bytes. For example, Windows-1252 writes the `Ö` in "MÖRK BORG" as the single byte `0xD6`, which on its own is not UTF-8. Copying through a Windows NFS mount is a common source.

Grimoire can't reliably guess which character was meant (the same byte is `Ö` in one code page and `Ц` in another), so it never renames anything for you. It does this instead:

- **The scan skips that entry** and carries on with everything else. The log shows a warning naming the path, with `�` in place of each bad character and a guess at the intended spelling:

  ```
  Skipping '/app/library/books/M�RK BORG': its name is not valid UTF-8 (read as Windows-1252 it would be '/app/library/books/MÖRK BORG'). Rename it on the share to include it in the library.
  ```

- **The file manager lists it greyed out**, with `�` for each bad character and a `?` icon that explains the problem. It can't be opened, selected, moved, renamed, or deleted from Grimoire, because its real name can't be sent to the browser.

Older versions handled this badly: one such name stopped the whole scan, so no new systems were added anywhere, and the file manager showed "Internal Server Error" with `UnicodeEncodeError ... surrogates not allowed` in the container log.

**Fix** - rename the entry on the share itself, then rescan. To list every affected path, run this against the container (it reads your `LIBRARY_PATH`, so it works whatever the mount is):

```bash
docker exec -i grimoire python3 - <<'EOF'
import os
for root, dirs, files in os.walk(os.environ.get("LIBRARY_PATH", "./library")):
    for name in dirs + files:
        raw = os.fsencode(os.path.join(root, name))
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            print(raw, "->", raw.decode("cp1252", "replace"))
EOF
```

On the Linux host or NAS that holds the files, [`convmv`](https://www.j3e.de/linux/convmv/) can fix them all at once. Run it without `--notest` first to preview the changes:

```bash
convmv -f cp1252 -t utf-8 -r /path/to/your/library            # preview
convmv -f cp1252 -t utf-8 -r --notest /path/to/your/library   # rename
```

To stop new names arriving this way, copy files onto the share over SMB or from a Linux or macOS machine rather than through a Windows NFS mount.

---

## How do I zoom in on a page?

In the reader's **Page** and **Spread** modes, the toolbar has a zoom cluster - minus, the current level, and plus - with a reset button that appears once you are zoomed in. Zoom runs from 100% to 800%: in 25% steps up to 200%, then 250%, 300%, 400%, 500%, 600% and 800%. Scroll and pinch zoom smoothly in between.

There are also keyboard shortcuts:

| Key | Action |
| --- | --- |
| `+` or `=` | Zoom in |
| `-` | Zoom out |
| `0` | Reset to 100% |

While zoomed, drag with the mouse (or one finger on touch) to pan around the page. Pinch-to-zoom works on touch devices as usual.

Zoom stays when you turn the page, so a small-print book can be read zoomed in. You keep the column you were reading and land at the top of the next page, or the bottom of the previous one. Opening another book, switching between Page and Spread, or pressing reset puts it back to 100%. While zoomed, a swipe pans instead of turning the page; use the arrows in the toolbar.

Past about 200% the page sharpens in patches a moment after you stop zooming or panning: Grimoire renders just the part you are looking at in full detail and lays it over the page, so text stays crisp at 800% without the server rendering an enormous image of the whole page.

**PDF** mode is the browser's own PDF viewer on a computer, so use its built-in zoom there instead. On a phone or tablet, whose browsers can't show a PDF inside a page, PDF mode opens Grimoire's own viewer: the whole book scrolls as one column, and you pinch to zoom.

> Past 150%, Grimoire re-requests the page at a higher render resolution so text stays sharp rather than being scaled up. The 200% ceiling is where the source render stops being able to keep up.

---

## Can I make the scroll wheel zoom instead of turning pages?

Yes - **Settings → Preferences → Reader → Scroll wheel** offers three choices:

- **Turn pages** - scrolling moves through the book (the default)
- **Zoom** - scrolling zooms in and out, centred on the cursor
- **Nothing** - scrolling is left alone, so a zoomed page scrolls normally

Whichever you pick, **Ctrl + scroll** (**Cmd + scroll** on macOS) always zooms, matching the browser-wide convention.

---

## How do I stop my phone locking while I read at the table?

Turn on **Settings → Preferences → Reader → Keep the screen awake** (or **Keep screen awake** in the reader's **⋮** menu). The screen then stays on while a book, a character sheet or a campaign note is open, and is free to lock again once you leave it. The choice is saved per browser.

It needs Grimoire on an HTTPS address, or on `localhost`: browsers don't allow it on a plain `http://` one, and the setting is greyed out there. A phone in battery saver may still refuse.

---

## How do I configure OIDC with Authentik?

Below is a complete setup for Authentik that maps groups to Grimoire roles and controls NSFW access via a separate group.

### 1. Create the groups

In Authentik, create these groups:

| Group | Purpose |
|---|---|
| `grimoire-admin` | Full admin access |
| `grimoire-gm` | GM role |
| `grimoire-player` | Player role |
| `nsfw` | Grants explicit content access to non-admin users |

Assign your users to the appropriate groups.

### 2. Create a custom scope

Go to **Customization → Property Mappings** and create two **Scope Mappings**.

**Name: `Grimoire Groups`**
**Scope: `groups`** - maps Authentik groups to Grimoire roles:

```python
groups = [group.name for group in user.ak_groups.all()]

grimoire_groups = []
if "grimoire-admin" in groups:
    grimoire_groups.append("admin")
if "grimoire-gm" in groups:
    grimoire_groups.append("gm")
if "grimoire-player" in groups:
    grimoire_groups.append("player")

return {"groups": grimoire_groups}
```

**Name: `Grimoire Permissions`**
**Scope: `permissions`** - controls explicit content access:

```python
groups = [group.name for group in user.ak_groups.all()]

if "grimoire-admin" in groups:
    return {
        "permissions": {
            "viewNSFW": True
        }
    }

explicit = "nsfw" in groups

return {
    "permissions": {
        "viewNSFW": explicit
    }
}
```

### 3. Configure the provider

In your Authentik OAuth2/OIDC provider:

1. Open (or create) your **OAuth2/OpenID Provider**.
2. Scroll to **Advanced Protocol Settings**.
3. Under **Scopes**, click **Add** and select both `Grimoire Groups` and `Grimoire Permissions` from the list.
4. Save the provider.
5. Note your **Client ID** and **Client Secret** from the provider's overview page.

### 4. Configure Grimoire

In Grimoire **Settings → Sign-in**:

1. Tick **Enable OpenID Connect** - the rest of the fields appear once it is on.
2. Set **Issuer URL** to your Authentik application's issuer (e.g. `https://authentik.example.com/application/o/<app-slug>/`) and click **Autopopulate**.
   > Authentik's token issuer often differs from the provider URL. If login fails with an issuer mismatch, copy the `iss` value from a decoded token and paste it into the **Token Issuer** field.
3. Paste your **Client ID** and **Client Secret**.
4. Register the displayed **Redirect URI** in your Authentik provider.
5. Set **Groups Claim** to `groups`.
6. Set **Advanced Permissions Claim** to `permissions`.
7. Enable **Auto-register** if you want accounts created automatically on first login.

---

## How do I configure OIDC with Google?

Google works with Grimoire's built-in OIDC client — no intermediary IdP needed. Setup is a Google Cloud OAuth client plus a handful of Grimoire settings.

### 1. Create the OAuth client in Google Cloud

1. In [console.cloud.google.com](https://console.cloud.google.com), create a project (any name).
2. **APIs & Services → OAuth consent screen**: User type **External**, fill in the app name and support email. The default non-sensitive scopes (`openid`, `email`, `profile`) are all Grimoire needs — no Google verification required.
3. **Publish** the consent screen. Leaving it in **Testing** status also works but caps you at 100 explicitly listed test users and shows everyone an "unverified app" warning interstitial.
4. **APIs & Services → Credentials → Create credentials → OAuth client ID** → type **Web application**. Add the Authorized redirect URI:

   ```
   https://<your-grimoire-host>/api/auth/openid/callback
   ```

5. Copy the **Client ID** and **Client secret**.

> Edits to redirect URIs can take 5–15 minutes to propagate on Google's side. A `redirect_uri_mismatch` error immediately after saving usually just needs patience, not more configuration.

### 2. Configure Grimoire

In **Settings → Sign-in**, tick **Enable OpenID Connect** (the fields below appear once it is on), then:

1. Set **Issuer URL** to `https://accounts.google.com` and click **Autopopulate** — or enter the endpoints by hand:

   | Field | Value |
   |---|---|
   | Authorization endpoint | `https://accounts.google.com/o/oauth2/v2/auth` |
   | Token endpoint | `https://oauth2.googleapis.com/token` |
   | Userinfo endpoint | `https://openidconnect.googleapis.com/v1/userinfo` |
   | JWKS URI | `https://www.googleapis.com/oauth2/v3/certs` |

2. Enter the **Client ID** and **Client secret** from step 1.
3. Set the **signing algorithm** to `RS256` — Google signs ID tokens with RS256 only, so pinning it rejects anything unexpected.
4. Google publishes no end-session endpoint; leave that field empty (logout stays local, which is what you want).
5. Button text: `Sign in with Google`.

### 3. Decide who gets in

- **Match by: email** with **Auto-register OFF** — recommended for a personal library. The user table becomes your allowlist: create each person a user with their Google account email (password can be left empty — the account is OIDC-only). Anyone else who signs in at Google is rejected with *"no matching user and auto-register is disabled"* and gets no session.
- **Auto-register ON** means *any* Google account on Earth can create itself a user. Only do that behind some other gate.

Password login can then be disabled (**Settings → Sign-in → Password Authentication**, or the `ALLOW_PASSWORD_AUTHENTICATION` environment variable). The in-app switch only turns off once single sign-on is configured, so you can't lock everyone out by accident, and OpenID Connect can't be turned off while password login is off. Tip: keep one password-capable admin documented somewhere safe — re-enabling that variable is your recovery path if the OAuth client ever breaks.

### If you pin the settings by environment variable instead

All of the above exists as `OIDC_*` environment variables (listed in [Configuration](configuration.md)), which locks the corresponding fields in the UI. One Docker Compose trap: **compose does not pass `.env` variables that the service's `environment:` block doesn't list.** Setting `OIDC_*` only in `.env` looks correct and silently does nothing — every variable needs a line in both files.
