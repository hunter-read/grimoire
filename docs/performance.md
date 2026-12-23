# Performance and indexing

How Grimoire indexes your library, what OCR costs, and the knobs worth turning on a small
device or a large collection.

---

## Indexing

On first startup Grimoire scans the library and indexes every PDF page for full-text search. This can take several minutes for large collections. The index is stored in the data volume and subsequent startups are fast.

The first start after upgrading to 1.11 reorganises the search index once, so a book's pages can be looked up without reading the whole index. On a very large library this takes a few minutes. It is logged as it goes, is safe to interrupt (the next start carries on from where it stopped), and needs about twice the index's disk space while it runs. Books already indexed stay searchable afterwards without being re-read.

New files are picked up by themselves while the library is [watched for changes](file-management.md#watching-for-changes), the default. Use the **Rescan** button in the sidebar to pick them up by hand, or configure a scheduled rescan in **Settings → Library → Scanning** - on a slow server you can turn watching off and scan at a quiet hour instead.

## OCR

Some PDFs contain only scanned page images with no embedded text layer (common with older, scanned game books). These can't be full-text searched from their text layer alone and show an **Image Only** badge.

The default Grimoire image bundles the [Tesseract](https://github.com/tesseract-ocr/tesseract) OCR engine (English), so scanned image-only PDFs are run through OCR and their recognised text is added to the search index. Books indexed this way show an **OCR** badge. No extra container or service is required.

OCR runs quietly in the background, so it never holds up the rest of your library. A scan indexes all your regular (text-based) books, maps, tokens, and audio first - those are searchable right away - and then works through the scanned books afterward. Even if you add 100+ scanned books at once, the rest of your library stays available while they're being processed.

### Scans with a few pages of text

Some scanned books carry a handful of real text pages - a digitally-set cover or appendix, or a web enhancement bundled into the back. Those pages used to make the whole book look like a text book, so the rest of it was never read. Now a book whose own text covers less than half of its pages is treated as a scan and read with OCR, keeping the text pages it already had. `OCR_MIN_TEXT_COVERAGE` sets that share: `0.5` by default, `0` to only OCR books with no text at all (the old behaviour), `1` to OCR anything short of complete.

A page counts toward that share only if it carries at least `OCR_MIN_PAGE_CHARS` characters (`100` by default). A scan with its chapter title stamped on every page has text on every page, but none of it counts, so it is read with OCR as well. Some scans have a partial text layer instead: the tables and sidebars come through but the prose does not, which can leave a few hundred characters a page. The default leaves those alone. Raising `OCR_MIN_PAGE_CHARS` (to `600`, say) catches them, but it also sends every sparse digital book, such as a book of tables or handouts, through OCR, so raise it only if your library needs it.

A digital book that is mostly full-page art - a map pack, an art book, a bundle of handouts - looks the same to that test. So before reading such a book in full, Grimoire reads a few of its picture-only pages as a sample. A scanned page gives a page of words; a map or an illustration gives a handful. If the sample reads like artwork, the book keeps its own text and isn't read with OCR, and the log says so. To read it anyway, use **Re-OCR…** from its actions menu, which reads the whole book without sampling it.

This applies when a book is indexed: added, replaced, or re-scanned. Books already in your library are left as they are. To fix one, open its actions menu (**⋮**) and choose **Re-OCR…**, which is offered for any PDF whose text covers less than `OCR_MIN_TEXT_COVERAGE` of it.

Scanned books are also processed **page by page**, and progress is saved as it goes. If the server restarts (or you stop and start a scan), OCR simply picks up where it left off instead of starting the book over - so even a very large scanned book will finish, however long it takes.

- **Progress:** the admin scan status shows an OCR phase with a progress bar and the book currently being processed.
- **Disable OCR:** set `OCR_ENABLED=false`. Scanned image-only PDFs are then left unindexed, the same as on the slim image.
- **Slim image:** the `-slim` tags (e.g. `hunterreadca/grimoire:v1.5.0-slim`, `:slim`) omit Tesseract for a smaller image. OCR is automatically disabled there.
- **Upgrading to OCR:** if you enable OCR later (or switch from a slim image), any books that were previously skipped as image-only are automatically queued for OCR on the next scan.
- **Additional languages:** set `OCR_LANGUAGES` to a `+`-joined list of Tesseract language codes (e.g. `eng+deu+fra`). The extra languages' data files must be present in the image - mount a directory of `.traineddata` files (or point `TESSDATA_PREFIX` at one) to add languages without rebuilding. A comma, semicolon or space between codes is read as `+`. When OCR starts, the log names any language in `OCR_LANGUAGES` that has no data file installed.
- **Pages OCR can't read:** a page Tesseract fails on is skipped and counted, like one that runs past `OCR_PAGE_TIMEOUT`, and keeps any text it already had; the log says why, once per book for an error that repeats. A book none of whose languages are installed is left queued and read on the next run once the language data is added. A book whose every sampled page fails - usually a PDF that can't be rendered at all - is tried again on the next run, but only three runs in a row: after that it is badged **OCR failed** and left out of the queue, rather than costing a sample of page renders on every scan. Any pages that carry their own text stay searchable. **Re-OCR…** tries it again, and so does restarting with a different `OCR_LANGUAGES`. A book whose pages all read but held no text at all is logged as having none, not as searchable - usually a scan too coarse to read, which **Re-OCR…** at a higher DPI may fix.
- **Each book's own language:** before a book is OCR'd, Grimoire looks up its language - the book's **Language** field first, then `dc:language` in its `.opf` sidecar, then the PDF's own language setting (`/Lang`). That language is read first, followed by `OCR_LANGUAGES`, so a German book in a library set to `eng` is read with `deu+eng`. This only works when the language's data file is installed; if it isn't, the book is read with `OCR_LANGUAGES` and the log names the language file that would have helped. To read a book again after correcting its language, use **Re-OCR…**.

### Speeding up OCR

Scanning a large book takes a while, and it happens quietly in the background - you can browse and search the rest of your library the whole time, and OCR picks up where it left off if the server restarts. If you have a big collection of scanned books and want it to finish faster, two optional settings help:

- **`OCR_CONCURRENCY`** - how many scanned books to work on at once. The default is `1`, which is gentle on small devices. If you're running on a machine with several CPU cores and plenty of memory to spare, raising this (e.g. `2`–`8`) processes books in parallel and gets through the queue faster. On a small device like a Raspberry Pi, leave it at `1`. Set it to `0` to turn OCR off entirely - handy if OCR keeps failing or running your machine out of memory and you just want it to stop, without switching to the slim image.
  - Each parallel worker uses roughly 50–250 MB of RAM depending on the pdf page image size, so make sure you have that much to spare per unit, and don't set it higher than the number of CPU cores (virtual/hyper-threaded cores count) or the workers just compete for the same processors without going any faster.
- **`OCR_DPI`** - how sharp the scanned pages are rendered before reading them (default `150`). Lowering it (e.g. `120`) makes OCR faster and lighter; raising it (e.g. `200`–`300`) can improve results on faint or low-quality scans at the cost of speed. Note: OCR scanned books can be individually rescaned at a higher DPI if needed from the application.
- **`OCR_PAGE_TIMEOUT`** - how long a single page may take before Grimoire gives up on it and moves to the next one (default `120` seconds). This exists so one pathological page can't stall a book forever, but how long a page takes depends on how *dense and noisy* the scan is far more than how big it is: on a low-power CPU an ordinary page might read in 13 seconds while a cramped, speckled one needs four minutes. When that happens the slow pages are skipped and their text never becomes searchable. If your logs mention pages being skipped, or a book is badged **OCR 14/206**, raise this (e.g. `600`) and re-read the book. Raising it costs nothing when pages finish quickly - it is a ceiling, not a delay. Set it to `0` for no limit at all, if you would rather wait indefinitely than lose text.

A rough guide: a small always-on device (like a Pi) is happiest at the defaults; a typical NAS can handle `OCR_CONCURRENCY=2`; a powerful desktop or server can go higher. It's safe to start low and raise it later - the queue just continues faster.

### When a book is only partly read

A scanned book that OCR'd cleanly is badged **OCR**. If some of its pages were skipped - they took longer than `OCR_PAGE_TIMEOUT`, or reading them failed - it is badged **OCR 14/206** instead: amber, and showing how many pages were actually read. Those pages are not in the search index, so searching the book will quietly miss that text.

The fix is to give the slow pages more time: raise `OCR_PAGE_TIMEOUT` (see [Speeding up OCR](performance.md#speeding-up-ocr)), restart, then re-read the book from its actions menu (**⋮** → **Re-OCR…**). Skipped pages are also logged as warnings when the book finishes, so `docker logs grimoire` will name them.

### Re-OCR a single book at a higher DPI

`OCR_DPI` sets the resolution for the whole library, and `150` is usually plenty. But the occasional faint or low-quality scan reads better at a higher resolution. Rather than raise the global default (and re-OCR everything), you can re-OCR just that one book: on an OCR-badged book, open the actions menu (**⋮**) and choose **Re-OCR…**, optionally enter a DPI (e.g. `300`), and run it. The book is re-read in the background at that resolution while the rest of the library is untouched; leave the DPI blank to re-OCR at the global default. It appears for scanned and OCR'd books, and for books whose own text covers less than `OCR_MIN_TEXT_COVERAGE` of their pages (see [Scans with a few pages of text](#scans-with-a-few-pages-of-text)), and requires GM or admin.

### Re-scan &amp; re-index a single book

Edited a PDF in place (embedded encounter notes, added errata)? Its search index goes stale until the next full library rescan. Instead, on that book open the actions menu (**⋮**) and choose **Re-scan &amp; re-index** to re-read just that file: its page count and thumbnail refresh, and its text is re-extracted and re-indexed in the background (an image-only PDF is re-queued for OCR). Works for any PDF and requires GM or admin.

## Page rendering

PDFs are rendered page-by-page server-side as WebP images rather than streamed as raw files. This keeps the viewer fast on mobile and avoids loading large files into the browser. Switch to PDF view anytime from the toolbar - the browser's own viewer on a computer, and Grimoire's own on a phone or tablet, whose browsers can't show a PDF inside a page.

Pages are rendered in separate render worker processes, not in Grimoire itself, as are tables of contents and exports. If a damaged PDF crashes the PDF library, only that page (or export) fails: the worker is replaced and Grimoire keeps running. A worker starts when someone opens a page and stops once nobody has read anything for `PAGE_IDLE_RELEASE` seconds.

**`RENDER_WORKERS`** (default `1`) sets how many there are. Each book is always rendered by the same worker, so a second worker helps when several people read *different* books at once. Turning 12 pages in each of 8 illustrated books at once on a 10-core machine:

| `RENDER_WORKERS` | Pages per second |
|---|---|
| `0` (inside Grimoire, the old behaviour) | 10.8 |
| `1` | 12.3 |
| `2` | 19.1 |
| `4` | 23.4 |

Four workers fall short of four times one because books are shared out by a hash of their path, not by load: with 8 books, one worker got 4 of them and another none. More workers than CPU cores never helps. `RENDER_WORKERS` is cheaper than raising `WORKERS` for render speed: a render worker is about 50 MB plus what it is rendering, against 125-190 MB for a whole extra app worker.

Set `RENDER_WORKERS=0` on a host that is very short of memory: rendering then happens inside Grimoire as it used to, without the crash protection. See [Memory use](#memory-use) for the trade-off.

With `RENDER_WORKERS=0`, Grimoire has to share itself with its own renders. The PDF library holds Python's interpreter lock for the whole time it draws a page, so while Grimoire draws a page itself nothing else in it runs - not the web server, and not the health check. Three things keep it answering:

- **One page at a time.** Two can't be drawn side by side anyway, and this way the rest of Grimoire waits behind one render, not a queue of them.
- **Other work goes first.** Before each page, Grimoire checks whether anything else wants to run and lets it. A request that is part-way through being answered is let finish, not made to wait again every time it pauses. Other requests get at least half of the time during a burst, such as a deep zoom asking for dozens of tiles at once.
- **Slow pages are drawn in strips.** A page expected to take much longer than a tenth of a second is drawn in strips of about that long, eight at most, with the same check between strips. Grimoire goes by how long its recent renders took, so a host that draws pages quickly draws them whole, and a slow host, where one page could hold everything up for seconds, cuts them up.

Strips are not free, which is why only slow pages get them: the PDF library decodes a picture again for each strip that crosses it. On a fast machine the difference is within a few percent of drawing every page whole; on a slow one, a heavily illustrated page takes anything from a little longer to about twice as long. Where a picture is drawn larger than its own resolution, a strip boundary can leave one row of it a pixel out, the same as at the edge of a zoom tile. A render worker has none of these costs, and keeps Grimoire more responsive still, so `RENDER_WORKERS=1` remains the better choice wherever its memory can be spared.

### The burst probe

`backend/tests/test_render_burst_probe.py` checks this against a real server. It starts Grimoire with a library of its own and asks for 60 zoom tiles at once, none of them rendered yet, from a generated book of heavily illustrated pages. While they render, it times `/api/health` and `/api/books` every 50 ms. It fails if any health check takes a second or more, or if any request is answered 500. Being refused with a 503 past `RENDER_QUEUE_LIMIT` is expected. The probe takes about 15 seconds and is skipped unless you ask for it, so it isn't part of the normal test run or CI:

```bash
RENDER_PROBE=1 python3 -m pytest backend/tests/test_render_burst_probe.py -s
```

It prints what it measured. `RENDER_PROBE_WORKERS` sets the server's `RENDER_WORKERS` (default `0`), `RENDER_PROBE_TILES` sets the size of the burst (default `60`), and `RENDER_PROBE_PDF=/path/to/book.pdf` zooms into a book of your own instead.

Measured on a 10-core Apple M1 Pro that was loaded by other work at the time (load average 7-10), four runs each:

| `RENDER_WORKERS=0` | Slowest health check | Slowest `/api/books` | Burst took |
|---|---|---|---|
| Renders run freely (1.11.1 and earlier) | 1.4-2.3 s | 2.3-2.4 s | 3.4-3.5 s |
| Turns, strips by the clock | 0.23-0.46 s | 0.40-0.63 s | 3.3-3.8 s |

Each run answered 16 tiles and refused 44 with a 503, and none answered 500. The slowest check is one sample out of a few dozen on a busy machine, so it moves from run to run; treat the probe's one-second bar as a target to measure on your own hardware, not a guarantee. The same probe with `RENDER_WORKERS=1` gave a slowest health check of 0.12 s and a burst of 2.7 s, which is why one render worker stays the default.

Drawing every page in small fixed strips instead was tried first. It kept the health check at 0.5-0.8 s in this probe but cost far more: the burst took 4.7-4.9 s, and reading four illustrated books in-process took up to 1.8 times as long as drawing their pages and zoom tiles whole. Going by the clock keeps that within a tenth on the same books.

**`RENDER_QUEUE_LIMIT`** (default `16`) caps how many pages and zoom tiles may be rendering or waiting to render at once, counting the pages AI assistants ask for over [MCP](mcp.md). Each one ties up a request thread until its render finishes, so without a cap a big book opened or a deep zoom could leave nothing to answer anyone else. Past the cap, a page that isn't rendered yet gets a "busy, try again" answer and the reader (or the assistant) asks again a second or two later; pages already rendered are always served. Raise it alongside `RENDER_WORKERS`, but going far past `20` leaves little room for other requests during a burst.

## Memory use

Out of the box Grimoire runs a single worker process and settles at roughly 250 MB once your library is scanned. Reading adds to that temporarily: rendering an illustrated page decodes its images to full size, which can take a few hundred MB while someone is turning pages. Grimoire hands that memory back automatically - every `PAGE_RECLAIM_INTERVAL` renders, and again once nobody has read anything for `PAGE_IDLE_RELEASE` seconds - so it returns to its idle footprint after a reading session.

A library scan grows it too, and so does a busy stretch of browsing and searching. That memory is handed back when the scan finishes, and again once nobody has asked the server for anything for `IDLE_RELEASE` seconds (ten minutes by default). Measured after scanning a 2,500-file library: 355 MB before, 299 MB after. The first request afterwards takes a few milliseconds longer.

### When nobody is using it

Grimoire is meant to be left running, so it is built to do next to nothing while idle:

- Its background jobs (the scheduled rescan and backup, the library watcher, session clean-up) sleep until their next run instead of checking the clock.
- The web server wakes once a second, not ten times.
- An open page is told when something changes instead of asking again and again, and a hidden browser tab closes that connection until you come back. An open connection doesn't count as somebody using Grimoire, so memory is still handed back.
- The container's health check runs every 30 seconds and is kept as light as it can be.

Two settings do keep an idle server busy, and both are worth a look if `docker stats` shows Grimoire using CPU with nobody on it:

- **Watching a network share.** On NFS, SMB and similar mounts Grimoire cannot be told about changes, so it [lists the whole library](file-management.md#watching-for-changes) every `LIBRARY_WATCH_POLL_INTERVAL` seconds (two minutes by default). On a large library that is real work. Raise the interval, or turn watching off and use a scheduled rescan.
- **`WORKERS` above 1.** Each worker is a whole copy of the app and idles on its own. The workers also look every 10 seconds at the rescan and backup schedules, so a change saved in one reaches the one that runs them.

- **`WORKERS`** - see [Workers](#workers) below.
- **`RENDER_WORKERS`** - render workers exist only while someone is reading, but while they do, each costs about 50 MB on top of the memory its renders use, and its peak is higher than the same renders inside Grimoire would be (measured: about 415 MB in the worker against about 255 MB of growth in Grimoire, reading three illustrated books). Once reading stops the workers exit and Grimoire is back to its idle size - slightly below where in-process rendering settles, since none of the render memory was ever in Grimoire itself. `RENDER_WORKERS=0` trades the crash protection for the lower peak.
- **`PAGE_RECLAIM_INTERVAL`** - lower it (e.g. `3`) to keep peaks down when several people read at once; it costs a few percent of render speed.
- **`OCR_CONCURRENCY`** - each parallel OCR job adds 50-250 MB while it runs (see [Speeding up OCR](#speeding-up-ocr)).

### Workers

`WORKERS` defaults to `1`, which suits most servers: one worker serves many people at once on separate threads, and a single reader turns pages just as fast as with two. Each extra worker is a full copy of the app (roughly 125-190 MB).

A second worker pays off when several people turn pages nobody has viewed yet at the same moment: with four such readers on a 4-core host, one worker served 5.5 pages/s and two served 7.6 (1.9.0's two workers: 4.5). On 2 cores the gain was about 10%. Already-viewed pages come from the cache either way.

Raise it to `2` when all of these hold:

- Three or four people or more regularly read at the same time.
- Page turns feel slow when they do, and `docker stats` shows Grimoire at about 100% CPU (one full core) while other cores sit idle.
- The host has 4 or more CPU cores and ~200 MB of RAM to spare.

More workers than CPU cores never helps. With more than one worker, set `VALKEY_URL` too: otherwise each worker keeps its own page cache, sign-in rate limits and scan progress. Open pages still follow a scan that another worker runs, but an app that asks `/api/scan-status` can be answered by a worker that knows nothing of it. **Stop** still reaches the startup scan whichever worker runs it, but a rescan started from the app can be stopped only through the worker running it. Grimoire does not scale workers on its own - a new worker takes seconds and 125-190 MB to start, so it would arrive after a burst had passed.

## Memory after a backup or a large upload

`docker stats` and most dashboards count more than the memory Grimoire itself is using. Linux keeps files that were recently read or written in memory (the system's file cache) until something else needs the room, and charges them to the container that touched them. It is given back the moment anything on the host asks for memory, so it cannot cause an out-of-memory kill by itself, but it can make Grimoire look several gigabytes larger than it is. This is the operating system's cache, not Grimoire's own cache of rendered pages described under [Caching](#caching).

- **Backups** release what they touched as they run: the archive, and each file of 4 MB or more copied into it. Smaller files - covers, portraits, branding - stay cached, since Grimoire serves them on every page. On SQLite the database stays cached too: the backup reads all of it, but Grimoire reads it all the time, so a large database still shows up in the figure after a backup.
- **Uploads** are not released, because the scan reads each new file again straight away to index it. After uploading several gigabytes, expect the figure to stay up until the system reclaims it.

To see what the figure is made of, compare what the processes hold with what is cache. On cgroup v2 hosts (most current Docker and Podman installs) the two are `anon` and `file`:

```bash
docker exec grimoire grep -E "^(anon|file) " /sys/fs/cgroup/memory.stat
```

On older cgroup v1 hosts, including some NAS systems, the file is `/sys/fs/cgroup/memory/memory.stat` and the two are `rss` and `cache`:

```bash
docker exec grimoire grep -E "^(rss|cache) " /sys/fs/cgroup/memory/memory.stat
```

To keep the cache bounded, give the container a memory limit (`mem_limit: 2g` in Compose, `--memory 2g` on the command line). The system then reclaims the cache at that ceiling instead of letting it grow into free memory.

## Caching

Rendered pages are cached to disk by default. Provide a `VALKEY_URL` to use an in-memory Redis-compatible cache instead for faster repeat loads.

Cache entries are keyed by a hash of the source file's **contents**, so replacing a book with a different file at the same path automatically supersedes everything cached from the old one - pages, cover, and search text. The next rescan notices the change, and the reader picks up the new pages without a restart or a manual cache purge.

The on-disk cache is trimmed oldest-first back under `PAGE_CACHE_MAX_MB` (default 2 GiB) at startup and after each library scan.

## Large libraries

The galleries (Maps, Tokens, Audio, Models), a game system's shelf, and the Tags
page are built for libraries of a few hundred thousand files:

- **Only what you look at is loaded.** Grimoire does the searching, sorting,
  filtering, and folder grouping on the server, and the browser fetches one
  folder at a time as you open it, a page at a time as you scroll. There is no
  "page 2" - the list keeps going as you reach the end. Opening a gallery of
  180,000 tokens costs a few small requests, not the whole library.
- **Folder counts are exact before anything opens.** Each folder shows how many
  items it holds (under the current filters), so you can see where things are
  without expanding everything.
- **Folders start collapsed**, and folders that a new search or filter brings
  into view start collapsed too - expand just the ones you need.
- **Search understands field prefixes.** The search box on a gallery or a
  system's page accepts the same `field:value` syntax as the main search page -
  `tag:dungeon`, `title:goblin` on a gallery; `author:gygax`, `year:1985`,
  `code:PZO` on a system - so you can narrow a large collection in one step. See
  [Field-scoped search](api.md#field-scoped-search).
- **Thumbnails are cached by the browser.** Thumbnails carry cache validators,
  so revisiting a gallery or scrolling back re-uses the images already
  downloaded rather than re-fetching every one.

Rescans are built for the same size. A rescan walks each collection once and
looks each folder up in the database with a single query, reads only the rows
that changed, and reports progress about twice a second rather than per file.
On a library of tens of thousands of maps and tokens, a rescan that finds
nothing new takes seconds. The progress bar is sized from what the last scan
found, so the first import is the only one that counts the files first. While
a scan runs, its own database connection does not wait for the disk at each
commit: a power cut during a scan can lose its last few files, which the next
scan finds again, but cannot damage the database.

The database work behind these views is indexed: on a test library of 187,000
tokens, 18,000 maps, and a single system holding 30,000 books, every browse
request answers in well under half a second. Upgrading to the release that
introduced this builds those indexes once on startup, which takes a few seconds
per hundred thousand files.

## Live updates behind a reverse proxy

Open pages hold one connection to `/api/events`, over which Grimoire tells them what changed: scan progress, a player's hit points on the GM's screen, an edited note. It is ordinary HTTP (Server-Sent Events, not WebSockets), so most proxies need no setup. Traefik, Caddy, Cloudflare and Nginx Proxy Manager pass it on as they are, and Grimoire asks nginx not to buffer it.

If your proxy holds the connection back, nothing breaks: pages notice within ten seconds and go back to asking for scan progress and new log lines on a timer. The GM screen, notes and character sheets then show other people's changes only when you reload the page. To get live updates back, check that for `/api/events` the proxy:

- **doesn't buffer or cache the response.** In nginx that is the default for this path, unless your configuration ignores the header Grimoire sends (`proxy_ignore_headers X-Accel-Buffering`).
- **doesn't compress it.** Grimoire marks it `no-transform`, which most proxies respect. If yours compresses everything, leave out `text/event-stream`.
- **waits more than 20 seconds for data.** Grimoire sends something at least that often. The nginx default (`proxy_read_timeout 60s`) is enough.

With nginx, use HTTP/2 between the browser and the proxy (`http2 on;`). Browsers allow only six connections per site over HTTP/1.1, and each visible tab uses one of them. The rest of the setup is the usual one:

```nginx
server {
    listen 443 ssl;
    http2 on;
    # server_name and certificates as usual

    location / {
        proxy_pass http://grimoire:9481;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

With more than one [worker](#workers), a change made through one reaches pages connected to another through Valkey, or, without `VALKEY_URL`, through small files in the container's temp folder, about half a second later.

## Compression

Grimoire compresses its larger responses with gzip: the lists behind the library, galleries, search and tags, and the app's own scripts and styles. On a library of thousands of systems that makes the biggest list several times smaller, which matters most on a phone, on Wi-Fi or over a VPN.

Everything else is sent as it is. Images, audio, PDFs, archives and models are already compressed, downloads and live streams arrive as they are written, and nothing from sign-in, accounts, settings, campaigns or sharing is compressed, because compressing a response that holds a secret can help someone guess it.

This works alongside a reverse proxy: Traefik, Caddy, nginx and Cloudflare pass on a response that is already compressed. If you would rather your proxy did it - to use Brotli or Zstandard, say, or to spare a slow server the work - set `COMPRESS_RESPONSES=false`.

---

## See also

- [Configuration](configuration.md) - the full environment variable reference
- [Library structure](library-structure.md) - what gets indexed, per format
