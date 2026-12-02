# Changelog

All notable changes to Grimoire are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Release candidates are omitted; their contents are rolled into the stable release that followed.

## [Unreleased]

### Added

- **Maps, tokens and audio kept with your books can show in their galleries.** Turn on **Book-Folder Media in the Galleries** in Settings → Library → Files & folders (or set `BOOK_FOLDER_MEDIA_IN_GALLERIES`), and at the next scan a `Maps`, `Battlemaps`, `Tokens`, `Soundtrack`, `Music` or `Ambience` folder inside a game system under `books/` or `armory/` - or any folder holding an empty `.maps-container`, `.tokens-container` or `.audio-container` file - feeds the Maps, Tokens or Audio gallery too, with every folder beneath it. Nothing is moved, and the files stay on their shelf. In the galleries they sit under a **books** or **armory** folder, carry an **In books** or **In armory** badge, and link back to their shelf. Whoever can't see a book, system, category or folder can't see its files in the galleries either. See [Maps, tokens and audio kept with your books](docs/library-structure.md#maps-tokens-and-audio-kept-with-your-books)
- **Keep your own folder layout and link it into Grimoire's.** Symbolic links in the library are now followed: link a system folder, a category folder, or any folder below one to where your books already live, and Grimoire scans it, shows it in the file manager, includes it in folder downloads and watches it for changes. Grimoire only reads a linked folder - it never moves, renames, deletes or uploads anything in one - so your layout stays as you chose it. A link that loops back above itself is skipped, and in the file manager a link is marked **Link**, or **Broken link** when what it points to isn't there (in Docker, mount the link's target into the container too). See [Symbolic links](docs/library-structure.md#symbolic-links---keeping-your-own-layout)
- **An empty system can be deleted.** A system you described or gave a cover stays behind with 0 books when its folder is moved or renamed, since a scan never throws away your work. Open it, choose **Edit**, then **Delete system** to remove it, which frees its name for the system that replaced it. It is offered only while the system holds no books and no other systems, and a system a campaign is played in is refused. See [Renamed and deleted folders](docs/file-management.md#renamed-and-deleted-folders)
- **A campaign schedule can rotate between weeks.** Choose **Rotating** in the schedule editor to set different session days for each week of a two-, three- or four-week cycle - Friday one week and Saturday the next, say, or a week off in between - and pick a date in the cycle's first week. Upcoming sessions, availability, session notes and the calendar feeds all follow it. See [Session scheduling](docs/campaigns.md#session-scheduling)
- **Tokens can be changed after they are made.** A token saved from the token editor - to a character, to yourself in a personal campaign, or into a campaign's resources - keeps its art, frame, colours, size and placement. **Edit token** opens it in the editor exactly as it was, and saving replaces it; one in the resources keeps its place, category and visibility. While editing, **Send to a campaign** still saves a copy somewhere else. Tokens made earlier have nothing to reopen. See [Token editor](docs/token-editor.md)
- **Character tokens show on the campaign page.** A player's token sits beside their art in the member list, and a personal campaign shows yours on its Characters card. Click it to download it for your VTT. Whoever may set it can also make a new one, which opens the token editor ready to save it back as that token, or remove it. See [Token editor](docs/token-editor.md)
- **A game system can have a compendium.** Link content packs to a system from its edit form and its page gains a **Compendium** tab: every kind of content the packs hold - spells, classes, conditions, monsters, rules - with how many entries each has, a list you can search, filter and page through, and each entry on its own address so it can be bookmarked or linked from a note. A search box looks across every kind at once, and entries also turn up in a **Compendium** section of the global search, narrowed by its System filter. Rulesets written for the same sheets join in, so a table's house version of a spell sits beside the SRD's. A system can link several packs and one pack can serve several systems; the links survive the pack being uninstalled or updated. Each pack's credit is printed at the foot of every compendium page, word for word. See [Compendium](docs/compendium.md)
- **A naming pattern can cap a field's length.** `{title:80}` writes at most 80 characters of the title when renaming files onto the pattern, so long titles stop pushing filenames and paths past what a filesystem or sync tool accepts. Every field takes a cap, and reading filenames ignores it. See [Filename rules](docs/filename-rules.md#writing-a-pattern)
- **A system can be set up with the character sheets its players use.** Sheets linked from the system's edit form are listed on its page, and choosing one opens a new character already on that sheet. `/characters?new=<sheet id>` does the same from anywhere
- **Admins can install a character sheet for everyone.** **Install for everyone** in the sheet catalogue, or the matching box when pasting one, puts the sheet in every account: a new player can start a character straight away, and a system's compendium has the sheet to read. Only an admin updates or removes it. Anyone who installed or pasted their own copy keeps using theirs. See [Sheets for everyone](docs/characters.md#sheets-for-everyone-admin)
- **A content pack can declare content types of its own**, in its `_meta.json`, in the same shape a sheet uses. That is how a pack carries reference material no sheet picks from, such as conditions, rules and monsters: its entries are checked and indexed against those types even without a sheet, show in the compendium, and can be added to a ruleset. A sheet's own declaration still wins when both describe the same type. See [Pack layout](docs/api.md#pack-layout)
- **Character sheets can carry buttons.** One press makes several changes - a long rest that clears every counter it recovers and puts hit points back to their maximum - optionally after asking you to confirm. What a button writes is saved like an edit of your own, so anything it changed can be typed over afterwards. See [Buttons and questions](docs/characters.md#buttons-and-questions)
- **Character sheets can ask a few questions at once and write the answers.** A prompt is a window of questions - a level gained asks for hit points, then an ability increase or a feat picked from the catalog. A pick, a button, or a box you tick can open one, and a field changed by hand can follow up with writes or a prompt of its own. A long prompt comes a page at a time with **Back** and **Next**, and a page can be put off on its own. A prompt can always be put off with **Choose later**; one a pick opened waits under **Choices to make**, and what it added comes off again when you change that pick. A list of catalog entries in a prompt follows your answers as you give them. See [Buttons and questions](docs/characters.md#buttons-and-questions)
- **A sheet can open a prompt by itself when you open a character**, such as a new character's first level. It opens only for the character's own player, and put off, it opens again the next time for as long as it applies. See [Buttons and questions](docs/characters.md#buttons-and-questions)
- **Put a sheet's list in your own order.** Where a sheet allows it - your attacks, say, with your favourite weapon first - drag a row by its handle, or focus the handle and use the arrow keys. Something new starts at the top, a renamed row keeps its place, and one the sheet hides for now is back where it was when it shows again. See [Buttons and questions](docs/characters.md#buttons-and-questions)
- **A sheet's longer text can be laid out with Markdown** - lists, emphasis, tables and links in notes or a feature's description. Raw HTML is never drawn as markup. See [Buttons and questions](docs/characters.md#buttons-and-questions)
- **A sheet can show columns of a list that you don't type into**, such as what each level gave, which the sheet writes itself. The rest of the row, and adding, moving and removing rows, stay yours. See [Buttons and questions](docs/characters.md#buttons-and-questions)
- **What you note against a catalog entry can depend on the entry.** A sheet can show an **Attuned** box only on the magic items that need attunement and stop you ticking another past the limit, draw a line of its own for each entry you hold - an attack for each magic weapon you have equipped - and fill in an entry's notes when you add it, such as a wand's charges. See [Buttons and questions](docs/characters.md#buttons-and-questions)
- **The catalog browser can show a note beside each entry**, for what you pick it by but its name doesn't say - a weapon's mastery, a spell's school. See [Buttons and questions](docs/characters.md#buttons-and-questions)
- **claude.ai and other hosted AI apps can connect to Grimoire by signing you in, without an API key.** With `MCP_OAUTH_ENABLED=true`, adding Grimoire as a connector sends you to a consent page that names the app and the site it will send you back to, and lets you allow it read-only access or choose its permissions. Each person signs in to their own account, so one claude.ai organisation connector works for everyone on the server. Connected apps are listed with your API keys, where you can rename them, change their access or revoke them. See [Sign in with OAuth](docs/mcp.md#sign-in-with-oauth)

### Changed

- A long description in a content entry keeps its paragraphs when the entry is opened, in the sheet's content browser as well as the compendium
- **A backup no longer leaves gigabytes counted against Grimoire's memory.** Linux keeps files a program has just read or written in memory until something else needs the room, so after a large backup `docker stats` showed Grimoire holding about the size of the archive, sometimes for hours. Grimoire now tells the system it is done with the archive and the larger files it copied as the backup runs. On SQLite the database itself stays cached, since Grimoire reads it all the time, so a large database still shows up in the figure. See [Performance](docs/performance.md#memory-after-a-backup-or-a-large-upload)
- A file that fails partway through being copied into a backup now stops the backup, instead of being logged as skipped while a cut-off copy of it went into the archive, where a restore would have put a damaged file back. A file that cannot be opened at all is still skipped. A backup is also written out to disk in full before it appears in the list
- **A compendium with large packs is quicker to read.** Opening an entry now looks that one entry up rather than reading every entry of its kind, so it takes about the same time in a pack of thousands of spells as in a pack of ten. Turning a page reads in full only the entries on that page, and just the few values its filters and sort need from the rest
- **A library of thousands of systems opens faster.** The library and armory grids now ask for only the start of each system's description, which is all a card shows, and that roughly halves what a large library sends. Each system's cover is picked in the same pass that counts its books, and its tags are read without the rest of each tag's record. The system pickers in campaigns, book links, access grants and armies skip descriptions altogether. `GET /api/systems` takes a `description_chars` parameter for other clients that want the same

### Fixed

- Entries that sort the same - two spells with one name, say - now always come back in the same order, in the compendium and in a sheet's content browser. On PostgreSQL their order could change between pages, so turning a page could show one entry twice and skip another
- **A scan no longer skips a whole system when something else saves at the same moment.** On SQLite, a system being registered while anything else wrote to the database - often a startup task, as the server came up - was skipped for that scan with "database stayed locked", and its books with it. The scan now tries that system again straight away
- **A category change that cannot move a book's file no longer loses track of it.** Changing the category of several books at once moved their files one by one and saved them all at the end, so a failure partway through - a network share dropping out, say - left the files already moved with records still pointing at their old place. Each move is now saved as it happens, and one that fails leaves only that file where it was. A single book's category change is saved even when its file cannot be moved
- **A link in the library that leads back to itself no longer breaks the file manager.** Opening a folder that held one showed "Could not read that folder", and downloading the folder failed. The link is now listed as a broken link, like one whose target is missing, and the rest of the folder opens and downloads as usual
- **A few malformed requests no longer break things.** A saved filter whose settings were nested hundreds of levels deep was stored, and from then on listing your saved filters failed; a character sheet sent the same way installed and then could not be opened. Both are now refused when sent. Search text of tens of thousands of characters, a character or genre created with an empty campaign or parent, and a sheet naming a field with a number now get an error saying what is wrong instead of a server error
- **Changing a book's category no longer pulls it out of its subfolder.** A book in `Maps/Some Series/` set to *Map* was moved up into `Maps/`, losing its series folder. A book whose folders already match its new category now stays where it is. When a change does move files, the API now says where they went: `moved_to` from `PATCH /api/books/:id` and `moved` from `POST /api/books/bulk`. See [Changing a category moves the book](docs/file-management.md#changing-a-category-moves-the-book)
- **Standard folder names in the System Agnostic collection give the standard categories.** `Maps/` there was the category *maps* while every other system's `Maps/` is *map*. Moving a book in and setting its category kept undoing each other, moving the file back out each time. A folder named after a standard category - `Maps`, `Supplements`, `Magazines` and the rest - now files its books under that category, and books already filed under the old spelling are changed to match when you upgrade. A plural category you restricted to GMs or admins keeps its books, and books added to its folder later join them, so nobody's access changes; the log says how to move them over. Tags set on a subfolder of a renamed category move with its books. Any other folder name is still a heading of its own. See [Special collections](docs/library-structure.md#special-collections-system-agnostic--one-page)
- **A system shelf named like the family above it is scanned again.** A parent shelf inside a family of the same name - `Cepheus Engine/Cepheus Engine/` - or a shelf moved under a family while an older system still held its name, is registered under a suffixed name such as `Cepheus Engine (cepheus-engine--cepheus-engine)`. Every later scan then tried to take the plain name back, failed, and skipped the whole folder, so nothing added below it was ever indexed. The scan now keeps the suffixed name for as long as the plain one is taken, and switches to the plain name once it is free, with the shelf's editions following. Renaming the system in the UI still gives it a clearer name for good
- **A scanned book OCR can never read stops being retried on every scan.** When every page sampled from a queued book failed - usually a PDF that can't be rendered at all - it stayed in the queue for good, costing a sample of page renders and a warning on every run. It is now tried on three runs in a row, then badged **OCR failed** and left out of the queue, keeping any pages that carry their own text searchable. **Re-OCR…** tries it again, and so does restarting with a different `OCR_LANGUAGES`. A book waiting for a missing language is not affected: it stays queued until the language data is added. See [OCR](docs/performance.md#ocr)
- **Importing a large army roster no longer holds up everyone else.** Reading a big `.rosz` file ran in the same place Grimoire answers every other request, so pages and the health check waited until it finished. It now runs alongside them
- **A player's campaign notes list opens faster in a large wiki.** Listing, searching or exporting a wiki checked the player's membership again for every note, so a 500-note wiki took over a thousand identical database lookups. Access is now checked once per request
- **Keyboard focus in a sheet's questions and choices.** Opening a prompt or a choice from a character sheet now moves focus into it, Tab stays inside it, and closing it puts focus back on what opened it. Escape closes only that window, not the sheet behind it, and each question's options are grouped under the question's name for a screen reader. The About window and confirmation dialogs behave the same way
- **Text books saved as UTF-16 are readable and searchable.** A `.txt`, `.md` or `.rtf` file saved from Windows Notepad as "Unicode" was read as if it were an old Windows codepage, so the reader showed `ÿþ` and a gap between every letter, and search never found it. Grimoire now recognises UTF-16 and UTF-32 files by their byte-order mark, and UTF-16 saved without one when it is written in a Latin alphabet. Windows line endings no longer leave such a file as one long page either. A book already in the library picks up its text with **Re-scan & re-index** on its page
- **Scanned books read with a comma in `OCR_LANGUAGES` are no longer reported as read with no text.** `OCR_LANGUAGES=eng,deu` asked Tesseract for one language called `eng,deu`, so it loaded none and every page came out blank, while the book was reported as searchable and nothing in the log said why. Commas, semicolons and spaces now separate languages the same as `+`, the log names any configured language whose data isn't installed when OCR starts, a page Tesseract fails on is logged and counted as skipped instead of passing as blank (keeping any text it already had), a book Tesseract can't read at all stays queued until the cause is fixed instead of being marked read, and a book that reads but holds no text at all says so instead of claiming to be searchable. Books read with the old setting need **Re-OCR…** to pick up their text. See [OCR](docs/performance.md#ocr)
- **Names that start with a symbol share one `#` tab on the letter rail.** The rail filed "...In Spaaace!" under I and "#birdsecrets" under B, but the sort lists them at the top with the numbers, so the rail started with stray letters (`I`, `#`, `B`, `#`) before the real A. Every name that opens with a digit or a symbol now goes under `#`. Names starting with Æ, Œ, Ø, Ł or ß also go under the letter they sort with, so `Æ` no longer splits the A's in two
- **The campaign storage limit counts every image.** An admin's per-campaign upload total was checked only for files uploaded to a campaign's resources, so a GM could keep adding images to notes, or grow a token through the token editor, after the campaign was full. Both are now refused once the campaign would pass its limit. The art a token was made from, which the token editor keeps so the token can be reopened, counts too - a character's or the owner's token included - and is held to the per-file limit and refused while uploads are off. Replacing a token counts only what the new picture and art add, so one that is no larger is always saved. Admins are still exempt
- **With `RENDER_WORKERS=0`, a burst of page or zoom renders no longer stops the rest of Grimoire from answering.** While Grimoire drew pages itself, nothing else could run, so a deep zoom asking for dozens of tiles at once could hold up every other request, the health check included, for seconds. Now it draws one page at a time and lets other requests go first, and a page that would take long to draw is drawn in strips so that they can get in part-way through. Pages a host draws quickly are still drawn in one go, so reading is about as fast as before. See [Page rendering](docs/performance.md#page-rendering)
- **Retagged audio files show their new title, artist and album.** A track's title, artist, album and track numbers were read from its tags only when Grimoire first found the file, so replacing the file with a retagged copy, or retagging it on disk and rescanning, kept the old values, and the only way round it was to delete the track and lose its ID, tags and description. Now a replace upload reads the tags again, and so does a rescan for any file whose size or modified time changed, keeping the track's ID, tags and description. Tracks that went stale before this release are put right by a rescan with **Replace all metadata** - **Update missing metadata** fills only their blank fields
- **A player's save stays quick on a long page with GM secrets.** When a player saved a page that held the GM's hidden notes, Grimoire compared the old and new text character by character to put each secret back where it was, and on a long page that could take seconds or minutes while the save waited. Now it matches the unchanged start and end and the unchanged lines first, and compares only what changed, within a fixed limit, so the save is quick however long the page. A secret in a long stretch the player rewrote past that limit goes at the end of the page, as one whose surrounding text was rewritten always has
- **Picking a contents entry in PDF view on a phone goes to that page.** The page number changed but the old page stayed on screen, because the viewer was hidden behind the contents panel when the jump was made. The same went for search results and bookmarks
- **Going back to the library returns to where you were.** Opening a book and coming back used to land at the top of the library, or of a system's page, however far down you had scrolled. The same went for the maps and tokens lists after opening one
- **A guest's calendar subscription stops when guest access is turned off.** Turning guest access off ended guests' sign-in, but a calendar feed link a guest had made while signed in kept publishing the campaign's sessions until the guest was removed from the campaign. The feed now follows the same rule as the sign-in, and starts again if guest access is turned back on
- **A large library opens much faster.** With thousands of game systems the Library and Armory could take a second or more to show anything: the server looked up every system's cover book one at a time, and the browser built every card before drawing any. Covers are now found in a couple of queries for the whole library, and the first screenful of cards shows as soon as the list arrives, with the rest filling in behind it. Favorites, Tags and a system collection's page pick their covers the same way
- **The sidebar scrolls on its own in a short window.** When the window was too short for every link, scrolling to the bottom of the sidebar scrolled the whole page with it, leaving a blank band where the page should be until you scrolled back up. Now only the sidebar moves
- **One book can no longer make the OPDS feeds unreadable.** A title, description, author, tag or system name holding an invisible control character - typed into an editor or read from a file's embedded metadata - was copied into the feed as it was, and XML does not allow those characters, so e-readers showed an empty or broken catalogue. They are now left out of the feeds
- **Files in a campaign download in Firefox.** Saving a campaign file - a token sent from the token editor and opened in its own tab, or a handout that downloads - ended in "Failed". Each uploaded file also has a download button in the campaign's resources now, beside the link that opens it
- **A token can be set for your character in a personal campaign.** The token editor's **Send to a campaign → Set as a character token** only listed invited players, so in a campaign you run alone it said there were no characters to set art for. It now offers your own token there, kept apart from your character sheet's portrait. See [Token editor](docs/token-editor.md)

## [1.11.1] - 2026-11-19

### Added

- **The library stats split role-playing from wargaming, count variants, and you choose which ones the sidebar shows.** `/api/stats` adds systems, books, pages and book sizes for role-playing and wargame books apart, the size of the maps, tokens, 3D models and audio, and how many variants each collection holds beside its items. Every field it had before is still there, and each total is its two halves added up, so a Homepage widget can show, say, RPG books and wargame books side by side. The sidebar shows up to 10 stats in the order you drag them into: an admin sets everyone's default under **Settings → Sidebar**, and anyone can choose their own under **Settings → Preferences**. **All stats** at the foot of the sidebar, or in the **More** drawer on a phone, opens every stat, with systems, books and pages in a table by game type and a total row, every collection's size, and each collection's items and variants. Settings that hid or showed a stat keep working. See [Stats response](docs/api.md#stats-response)
- **Character sheet formulas can read one item of a list and work through a list row by row.** `at(list, i)` returns an item by position, counting from 0 or from the end with a negative index, and `at(list, i, 'col')` reads one of its columns or a picked entry's property, as `ref` does. `sum_each`, `max_each`, `min_each` and `count_each` work a formula out once per row, with `row` naming the row and every other name reading the character - so armour class can come from the best equipped armour plus the bonus of every attuned item. See [List fields](docs/api.md#list-fields)
- **PDF view works on phones and tablets.** Their browsers can't show a PDF inside a page, so PDF view there now opens Grimoire's own viewer: the whole book scrolls as one column, text can be selected, links work, and you can pinch to zoom. You can highlight, add text and draw on the pages, then save a copy of the PDF with those annotations in it. Phones can now pick PDF view at all - they used to be held to page view
- **An image in a campaign wiki page opens full screen when you click it.** It opens fitted to the screen; click it to see it at its own size and again to fit it back. On a phone you can pinch to zoom and drag to pan. Escape, the close button or a click outside the image closes it

### Changed

- **The content browser's filters narrow each other, and no longer disappear in a large catalog.** Choosing a class narrows the From filter to that class's features, and choosing a spell level narrows the schools to the ones that level has; each filter still lists all its own values, so a choice can always be changed back. A filter used to be hidden once it had more than 50 values, which hid From in any catalog with a few books of subclasses; it now stays up to 500. A character sheet can declare that one filter depends on another (`filter_depends`), and that filter then waits for its parent to be chosen and clears when the parent changes. See [`content_types`](docs/api.md#content_types)
- **Choosing a game system's cover starts with its own books.** The cover dialog for a system or a collection now opens on the library's book covers, showing only the books in that system and the ones filed under it, so you can pick one without typing its title. Untick "Only … and its sub-folders" to browse the whole library, or switch to Upload for an image of your own
- **Grimoire uses less CPU and memory when nobody is using it.** The server now wakes once a second instead of ten times, the container's health check costs a third of what it did, and the memory a library scan or a busy evening leaves behind is handed back to the system when the scan ends and again after ten minutes without a request (`IDLE_RELEASE`). See [When nobody is using it](docs/performance.md#when-nobody-is-using-it)
- A browser tab left open no longer keeps asking the server for scan progress, duplicate-scan progress and new log lines. It stops when the tab is hidden or after five minutes without input, and catches up the moment you come back. A page with a rescan button on every folder also asks once for all of them, where each button used to ask for itself
- The 3D model viewer redraws only while the model is moving. It used to redraw 60 times a second for as long as the page was open, which kept a CPU core and the GPU busy on a model nobody was touching
- The helper process that reads PDFs during a scan now exits before text recognition starts, not after it. On a library with many scanned books that frees several hundred MB for the hours OCR can take
- A reverse proxy on a Podman network is now trusted without setting anything, like one on a Docker network: `TRUSTED_PROXIES` now defaults to `127.0.0.0/8,::1,172.16.0.0/12,10.88.0.0/16,10.89.0.0/16`, adding the ranges Podman gives its default network and the networks `podman network create` and podman-compose make. If your LAN itself uses those ranges, set `TRUSTED_PROXIES` to just your proxy's address
- A campaign note or note template can hold up to 1,000,000 characters. Saving or importing a longer one is refused with a message giving the limit. Inside a note, a second `[[` now starts a new link, so `[[draft [[The Castle]]` links to The Castle; it used to look for a page called "draft [[The Castle"
- **A book's language is now picked from a list**, so each language appears once instead of as "English", "english" and "en". Existing books are switched over on upgrade, including codes such as `en` or `de-DE` and a language's own name such as "Deutsch". A language that isn't on the list, such as Latin or Thai, is cleared rather than kept, and so is a misspelling such as "Italan"; the upgrade's log names each value it cleared. Metadata you fetch, import or type in still saves even when its language doesn't match, and that language is left unset. A book's language field now holds one language; OCR can still read several from an `.opf` sidecar or the PDF
- **On/off environment variables accept `1`/`yes`/`on` and `0`/`no`/`off` as well as `true` and `false`**, in any case. They used to treat every word but `true` (or, for a few, `false`) as the other answer, so `RATE_LIMIT_ENABLED=1` turned sign-in rate limiting off and `DISABLE_EXTERNAL_ADD_ON_INSTALL=yes` left add-on downloads on. A value that is none of these is now logged as a warning at startup and the setting keeps its default; one that pins an in-app setting, such as `ALLOW_PASSWORD_AUTHENTICATION` or `OIDC_ENABLED`, is left unpinned. If you set one of these variables to anything other than `true` or `false`, check it still means what you intend. See [Configuration](docs/configuration.md#environment-variables)
- The GM screen's party overview shows a character's computed values, such as Evasion, only when the GM has installed that character's sheet. Without it the overview still shows the sheet's stored fields
- A character sheet whose formulas never settle on one answer now takes no longer to work out than one that does

### Fixed

- **Signing in with OIDC now brings you back to the page you opened.** A link to a book, a campaign or any other page, opened while signed out, used to land on the home page after the provider's sign-in. It now opens the page the link pointed to. A sign-in started from the home page, the sign-in page or a guest invite still goes to the home page
- **A game inside a collection you can't open now shows at the top level of the library.** A collection's access level does not apply to the games inside it, so you could see such a game, but the grouped library view left it out because its collection had no card for you. It now lists with the other top-level games, and its page and book paths no longer mention the collection
- A calendar feed no longer fails with a server error when one campaign's schedule holds a time, date or time zone it can't read. That campaign's unusable dates are left out, a bad time publishes all-day events, and every other campaign in an all-campaigns feed is still published. Saving a schedule now checks the time, time zone, week of the month and custom dates (each within ten years of today) and says which one is wrong
- A player's edit to a wiki page that leaves a backslash right where a GM secret sits now saves. It used to be refused with "This edit leaves a code block open"
- An image added to a campaign's resources now opens in the browser tab when you click it, instead of downloading. PDFs, SVGs and other files still download
- **An MCP client with a missing or wrong API key now gets a clear "not found" instead of a parse error.** After a `401` from `/mcp`, some clients look for an OAuth sign-in at `/.well-known/oauth-protected-resource` and then `/authorize`, `/token` and `/register`; Grimoire answered with its web page, and the client failed with "Unrecognized token '<'". Those paths now return a JSON `404`, and so do `/mcp` and `/opds` when MCP or OPDS is off and any `/api` address that doesn't exist. An `/api` address called with the wrong method now gets a `405` rather than the web page, and a `HEAD` request for a page or a file gets the same answer as `GET` rather than a `405`
- Importing campaign notes in which notes sit inside one another many levels deep no longer fails with a server error. An import of up to its 2,000-file limit now keeps every level of nesting. Importing many notes with the same title is also much faster: each one used to check every earlier name in turn before it found a free one
- An OpenID Connect sign-in no longer fails with a server error when the identity provider answers with something other than JSON, such as an HTML error page from a proxy in front of it, an empty response, or JSON of the wrong shape. The login page now says the sign-in failed and the server log says which response was at fault. A broken userinfo response is ignored, as an unreachable one already was, and **Discover** in the sign-in settings reports a bad discovery document instead of erroring. If no sign-in page can be found at all, the login button now returns to the login page with that message instead of showing a raw error
- **A failed change no longer looks like it worked.** In campaign notes, deleting a note, deleting or hiding several at once, changing a note's icon, visibility or sharing, and dragging notes to reorder them now say so when the server refuses, rather than failing silently. A multi-note delete that stops partway keeps the dialog open with the error and the notes it didn't get to, and confirming again finishes them. On the GM screen, a failed end-of-scene, session or rest no longer reports itself done, a panel change or a move the server refuses is undone instead of staying on screen, and a failed board export says so. Elsewhere, the same is true of saving tags on a map, token, audio track or 3D model, marking a book a favourite, answering a campaign invite, setting your availability, arranging a campaign's categories and resources, starting or stopping a library scan, and several admin settings: a failed save now shows why and puts back anything it had already changed on screen. A failed scan stop no longer leaves the Stop button stuck on "Stopping…"
- Image-only EPUB and DjVu books no longer get read again on every scan. Grimoire queued them for text recognition, which only reads PDFs, so they never became searchable and each scan opened every one of them again, which is slow on a library with many such books. They are now marked as having no text, as an image-only PDF is when text recognition is off, and books already stuck are cleared on upgrade. A scan also no longer restarts text recognition from the first page for a PDF it interrupted
- Watching the library for changes no longer floods the logs with "Inotify queue overflowed" warnings on a large library. Every read of a library file - a scan, a page render, a download - used to count as an event, and recovering from an overflow caused the next one, over and over, so the watcher could miss real changes
- Books with a missing font, such as an EPUB whose stylesheet names fonts it doesn't include, no longer fill the logs with "MuPDF error" lines every time a page renders. They still render as before, and the messages appear with `LOG_LEVEL=debug`
- **A map embedded in a campaign note keeps showing after the map is deleted from the library.** The campaign's copy of the map used to be the GM's alone, so everyone else who could read the note saw a broken image; it now shows to whoever can read the note, and keeps the embed's label. A map the campaign links as GM-only is the exception, and stays the GM's
- **A map page built on a map the campaign links as GM-only no longer shows that map to players or guests**, before or after the map leaves the library. They see the page and its pins with a note that the GM hasn't shared the map, rather than the map's name and a broken picture, and their export of the wiki leaves the map out. Share the map with them on the campaign's resources to show it
- **Deleting a campaign now deletes its uploads too.** Its banner, uploaded files and images, and its members' character art, tokens and sheets used to stay in the data folder, and in every backup, after the campaign was gone. They now go with it, and the same happens when the account that owns the campaign is deleted. Removing a member from a campaign also removes the art, token and sheet they uploaded to it, and replacing an uploaded sheet with a link removes the old file. A campaign moved to another account by a merge keeps its files
- Importing campaign notes from a Grimoire or LegendKeeper JSON file that holds a value of the wrong kind - a number where a title or text belongs, or something other than a list of pages - no longer fails with a server error. The import is refused with a message naming the field at fault. A LegendKeeper page whose formatting is malformed in places still imports, without the parts that can't be read

## [1.11.0] - 2026-11-13

### Added

- **A GM screen for every group campaign.** Only the GM sees it: a board of tools you drag into place and resize. Pin campaign notes, see the party's stats at a glance, and keep track of the table with counters for Fear or Malice, countdowns and progress clocks, token pools, a scratch note and an initiative tracker. Keep rules to hand in a rules reference, and roll on random tables for names, rumours or anything else. **End scene**, **End session** and **Rest** clear whatever you set to clear then. Copy a board from another campaign you run, share it as a file, or start from a community preset for your game. Marked Beta while it settles in
- **Map pages in the campaign wiki.** Build a page around a map from your library and drop pins on it that link to other pages, so a region map becomes a way into your world - click the pin on Waterdeep and you land on the Waterdeep page. The map pans and zooms, pins can be placed and moved from the keyboard too, and the GM can keep a pin hidden for a place the players haven't found yet. Pins follow their page when it is renamed, and only show to people who can see both the map and the page. If the map is later deleted from the library, every campaign using it keeps its own copy. Map pages come through wiki export and import
- **Diagrams in wiki pages.** A ` ```mermaid ` code block is drawn as a flowchart, timeline, sequence diagram, family tree and more, in the page and in the editor preview. Diagrams follow the light or dark theme, and the same blocks work in Obsidian, so they survive a Markdown export and re-import
- **The Armory, for wargames.** Put wargame books in an `armory/` folder beside `books/` (`armoury/` works too) and they get a shelf of their own under Library in the sidebar. It is laid out the way wargamers file things: armies under `Factions/<Faction>/`, and categories for army books, rules updates and errata, mission packs, campaign books, unit references and painting guides. A wargame and a role-playing game with the same name, such as BattleTech, are kept apart. See the library structure guide
- **Armies.** Import a BattleScribe or New Recruit roster (`.ros` / `.rosz`) with every unit's points, upgrades, stat lines and rules, or build a list by hand, then export it as text or download the original roster. Once a GM or admin links each publication a roster cites to a library book, a unit's rules open at the right page in your own books. Grimoire ships no points or rules text of its own
- **Leagues.** GMs and admins can run a league for a wargame, with a points limit and their own scoring for a win, draw and loss. Members register an army, log the games they play and follow the standings, and units keep their experience, honours and notes as the league goes on. The organiser can share library books with the league and invite guests with a code. A league guest only reaches their leagues, their own armies and the books shared with them, and keeps their armies and sign-in if they leave. Campaign guests stay out of leagues and armies
- Leagues and Armies sit in the sidebar under a new **Wargaming** heading, marked Beta while they are new, below Campaigns and Characters under **Role-playing**. Either can be hidden under Sidebar Visibility, and so can the Library itself, for a Grimoire that holds only wargames - it then opens on the Armory
- **Codex**, a steel-on-gunmetal theme, joins the built-in themes, with a crimson Codex Red in the community themes. Highlights that were always gold now follow whichever theme you pick
- **Getting around a large library is quicker.** Every browse page - the library, system collections, maps, tokens, audio and models - shows an A-Z rail beside a long list. Hover a letter to preview it, click or tap to jump there, or drag along it on a phone. It follows the sort you picked (decades for year, months for date added) and works from the keyboard
- Gallery folders open on a page of their own, with a path bar to step back up or across to a neighbouring folder, instead of flattening deep folders into "A / B / C" labels
- **Pin the folders and systems you keep going back to.** They sit in a strip at the top of the page and follow your account
- The address bar keeps the open folder, sort, search and filters, so a filtered view can be bookmarked, shared or come back to. Press `/` on a browse page to jump to its search box, and the library now has a search box of its own above the grid
- **Shared books in a container.** A book that belongs to a whole container rather than one of its systems - a Forgotten Realms sourcebook beside D&D 5e and 5.5e - goes in a `shared-library` folder inside the container. The container's page lists its systems first and the shared books underneath. If you already have a `shared-library` folder, it was treated as a system of its own; the next rescan moves its books onto the container and keeps their access settings. See the library structure guide
- **Show a book on more than one system's shelf without a second copy.** In the book editor, GMs and admins can link a book onto another system - the Midgard Worldbook under both Pathfinder and D&D, say. It stays one book with one set of tags, bookmarks and reading progress, marked **Linked** on the other shelf, and shows up in that system's search, feed and downloads. A link never shows a book to anyone who couldn't already open it, and links survive rescans and moves
- **Restrict a folder to GMs or admins.** Keep a GM's guide filed with a system's core books away from players without restricting the whole category: pick the folder under **Settings → Access & sharing → Folder Restrictions**, and everything beneath it is hidden from anyone below that level. Restrictions work on a read-only library and follow a folder that is renamed or moved in the file manager
- Character sheets can work out a list column for each row. A family record's Age can follow the campaign year minus each relative's year of birth, rather than being typed in again every time the year moves on; typing over it keeps your own value. Sheet authors add `default_from` to the column - see the character sheet reference
- A character sheet's tab can be named from a field, so a Squire tab reads as the squire's name once they have one. Sheet authors add `title_from` to `<g-tab>`
- **PostgreSQL support.** Grimoire can keep its database in PostgreSQL 15 or newer instead of SQLite: set `DATABASE_URL`. A command copies an existing install's SQLite database across and checks every row, leaving the SQLite file as it was. Everything works the same, but built-in backups on PostgreSQL hold your uploaded files and not the database, which you back up with PostgreSQL's own tools. See the PostgreSQL guide
- Uploading through the API with `on_conflict=replace` now works for maps, tokens, audio and 3D models as well as books. The file is swapped in place and keeps its tags, description, favourites and campaign links, instead of having to be deleted and uploaded again

### Changed

- **The first start after upgrading takes longer on a large library.** Grimoire reorganises its search index once - a few minutes on a very large library, logged as it goes and safe to interrupt - and needs about twice the index's disk space while it runs. Books stay searchable and are not re-read. Afterwards, reading a book's page text, re-indexing or re-OCRing a book, and deleting books are all much faster
- Rescanning a large library is much faster and lighter. A rescan that finds nothing new on a library of tens of thousands of maps and tokens takes seconds instead of minutes, and walks each folder once instead of three times - which matters most on a NAS or network share. Thumbnails of very large maps and poster-sized PDF pages take a fraction of the memory they did
- The Docker images are about 70 MB smaller (some 15% off both the default and `-slim` image), with the same tools inside
- Grimoire calls itself a tabletop library rather than a TTRPG library, now that it holds wargames too
- Wiki page titles can't contain `|`, `[`, `]` or a line break any more, since they could break `[[links]]` to the page after a rename. Imported titles have them replaced with a space

### Fixed

- Single sign-on works again with providers whose ID token carries its certificate chain in the header, which has been refused since 1.10.1
- Grimoire stops promptly on Linux and in Docker. Each page-rendering worker used to take five seconds to stop, at shutdown, on restart and whenever an idle one was retired
- Large downloads - archives, books, audio, maps, models, tokens, OPDS and backups - and add-on installs no longer tie up the database while they transfer, so a few slow downloads can't stall the rest of the app
- A campaign can be deleted again, along with its GM's account, when it has a resource in a custom category or other campaigns sit under it. Campaigns that sat under a deleted one stay, with no parent
- A campaign whose GM has lost campaign access is now read-only for everyone on every page, including wiki edits, sessions, session notes, availability and character details. Members can still decline an invitation, leave, or hide wiki pages from their own view
- A GM changing a player's availability on the campaign overview changes that player's row, not their own
- In campaign notes, double pipes typed right after a backslash (`\||`) are treated as plain text everywhere, instead of sometimes pairing with a GM secret further down the page and hiding the wrong text
- Code blocks in wiki pages show exactly what was typed: a `[[...]]` inside one no longer becomes a link or creates an empty page, and a GM secret inside one no longer splits it in two. Inline code sits inside its sentence again instead of breaking onto its own line
- Renaming a wiki page no longer changes how the pages that link to it read
- Searching for text with `%` or `_` in it finds that text, instead of treating the character as a wildcard that matched almost anything
- A character whose sheet works out a choice from a list opens again instead of failing. The choice reads as unset
- When a character sheet turns a typed field into a catalogue pick, characters saved before the change keep what was typed, shown as a custom entry
- Editing an entry in a ruleset's content list opens with the entry filled in. Before, the dialog opened empty, and saving it blanked the entry
- Bookmarking a text selection on the page a book opened at records that page, not page 1
- A share link with a broken address shows the link-not-found page instead of a blank one
- A damaged Universal VTT map shows as unreadable instead of failing
- Typing in an OpenID Connect setting while another one saves no longer loses what you typed
- If the scheduled-rescan settings fail to load, the page says so and offers **Retry**, instead of showing defaults that **Save** would write over your schedule
- A broken add-on folder is warned about once in the log, not every time add-ons are looked up. A note template copied into the add-ons folder by mistake now points you to the campaign wiki's **Templates** button
- A new account's username, and a converted guest's, must be 2-100 characters with no control characters. A blank one used to be accepted, and a campaign's name can no longer be blank either
- Lots of input Grimoire can't use now gets an error saying what's wrong instead of a server error - malformed JSON or addresses, out-of-range years and page numbers, impossible dates on a character sheet, over-long names, and a single value where a list belongs
- On PostgreSQL, a library scan that runs into a locked row skips just that file, folder or system and carries on, instead of failing every step after it

## [1.10.2] - 2026-11-05

### Fixed

- The favorite heart shows again on books and other items you haven't favorited yet. Since 1.10.1 it was invisible until you favorited something
- Book lists on a phone held upright give the title room again: it wraps onto a second line instead of being cut to a few letters
- Character sheets keep what you type while an edit is saving. Before, letters typed just as the sheet saved could vanish, and a row moved in a list could jump back
- Going back from a book to its system's page brings back the search and filters you had on that visit, not ones from an earlier visit
- **Who can see this** now saves from the bulk editor for books and systems, and can be applied to the whole selection with **Apply to all**. Before, only the single-item editor kept it
- Downloading a whole system, tag or folder as an archive starts straight away and uses far less server memory. Archives over 50 GB are refused with a message asking for a smaller part
- Setting a custom book cover uses much less server memory. Images over 40 megapixels are refused with a message saying the image is too large
- **Re-OCR** in a book's **⋮** menu works from the keyboard, and a DPI such as 300 is no longer refused
- Scanned pages that take too long to read no longer leave stray `tesseract <defunct>` processes on the server
- Importing wiki pages or a note template from a zip with an encrypted, damaged or Deflate64-compressed file says what's wrong instead of failing
- Changing an add-on's settings saves every change or none of them. Before, a failed save could still leave the add-on turned on
- A search containing a stray control character, such as one pasted from another program, no longer fails
- A handful of requests with out-of-range values - a page number past the end of a book, a negative list `limit`, an out-of-range page in the duplicate finder - are refused with a clear error instead of failing on the server

### Security

- **Check your `SECRET_KEY` before upgrading.** Grimoire now refuses to start if it is still set to `generate-with-openssl-rand-hex-32`, the placeholder from the README's example compose file before 1.6.0. Replace it with the output of `openssl rand -hex 32`, or remove the line to have one generated for you. Changing the key signs everyone out and ends existing feed URLs, share links and guest codes

## [1.10.1] - 2026-11-02

### Added

- **Custom book covers.** In a book's **Edit Metadata** panel, **Upload cover** replaces the cover Grimoire made from the first page - useful for an EPUB whose first page is blank, or a PDF that opens on a dust jacket or a sideways scan. Your cover shows up everywhere the book does, including the OPDS feed and Grimoire Codex DB, and a rescan never replaces it. **Remove custom cover** brings back the original
- **Screen reader and keyboard support across the whole app.** Every part of Grimoire can now be used with a screen reader and without a mouse
- Reading books with a screen reader: each page is read as headings and paragraphs, turning the page tells you which page you're on, and the contents, bookmarks, search and details panels take focus when they open and give it back when they close
- The library, game systems, tags, favorites and search have a **Skip to main content** link, a title and heading on every page, and say how many results are left whenever you filter or search
- Map, token, audio and 3D model galleries say how many items there are and which one you're on; the audio player reads out the track, the time and each chapter; and the play queue and soundboard pads can be rearranged with the arrow keys
- In campaigns, every dialog and popup works from the keyboard, the availability grid reads as a table, wiki pages can be reordered with Alt + arrow keys, and GM secrets are announced as secrets
- On the Characters page and in Settings, buttons say what they do, finished installs, imports and saves are announced, and errors are read out next to the field they belong to

### Fixed

- The **⋮** book menu, a system's **More links** menu and the reader's menu now work with the arrow keys, and Esc or Tab closes them. Before, they needed a mouse
- Selecting systems for a bulk edit works from the keyboard, and toolbar buttons show a focus outline again
- Text boxes, dropdowns, checkboxes and switches have an outline you can actually see in every built-in theme. Custom themes can set the new `border-control` colour
- In the reader, Cmd/Ctrl + F opens your browser's find bar without also favoriting the book, and Alt + arrow goes back without also turning the page
- On a map, token, audio or model page, Alt + arrow goes back without also jumping to the next item
- The looping battlemap video on a map page no longer plays by itself if your device is set to reduce motion
- Pages that fail to load now say so and offer **Try again**, instead of spinning forever
- Actions that used to fail without a word now tell you what went wrong, for example saving a system's details, editing a bookmark, favoriting, managing a campaign or renaming a tag
- Flicking quickly between maps, tokens, audio tracks or 3D models always shows the one you landed on, and one that has been removed says so
- A failed account deletion now shows its error
- **Who can see this** shows the setting you actually saved. A system or book restricted to GMs or admins used to reopen as **Everyone**, so the restriction looked unsaved and couldn't be lifted from the editor
- Moving several files at once carries on when one of them fails: that file stays put and is reported as skipped. Before, the whole move stopped partway, and the moved files kept showing at their old location until the next rescan
- **Play folder** plays every track in every subfolder. Large subfolders were cut off after 500 tracks
- On a PDF map, the scroll wheel and two-finger pinch zoom again and follow your reader setting, and once zoomed in you can drag the map around
- A sheet no longer warns you about a field it is hiding. The warning waits until the field is shown
- In a sheet's content browser, clicking an open entry closes it again
- A PDF, EPUB or DjVu that is slow to open no longer freezes Grimoire while a scan makes its thumbnail. A file that takes longer than 30 seconds is left without one
- A file that crashes the scan twice in a row - a huge image or 3D model, say - has its thumbnail skipped from then on, and the log names it. Replace or repair the file and it is tried again
- If the startup library scan stops unexpectedly three times in a row, Grimoire starts without it and tries again 30 minutes later, instead of retrying every time it starts. **Rescan** works as usual
- Exporting pages or maps, looking up a book's metadata and installing content packs no longer slow down the rest of Grimoire while they run
- Turning off or changing the scheduled rescan or backup while one is running really stops the old schedule. Before, rescans or backups could run twice, or keep going after being turned off, until a restart
- A new install running more than one worker (`WORKERS=2`) on Docker Desktop for macOS or Windows no longer fails to start with `table app_settings already exists`
- An audio track embedded in a campaign page is named after the track instead of "Audio"
- The live log in **Settings** no longer reads every new line aloud; it sums up new entries at most every ten seconds
- The search page's help no longer pulls focus back to itself, and closing it returns you to the help button
- A button with a loading spinner is read by its own name ("Save", not "Loading… Save")
- The server log is free of the deprecation warnings it used to print at startup and from every scan and render process

## [1.10.0] - 2026-10-29

### Added

- The Characters page can be sorted by name, system, campaign or sheet version as well as by when each character was last updated, and remembers your choice. Sorted by system or campaign, each gets its own heading; sorted by sheet, each card shows its sheet's version
- Other players' characters you can see through a campaign sit in their own **Party members** section on the Characters page, grouped by campaign. Each card names the player, and each campaign's group can be folded away
- A GM can give a character they prepared to one of their players: pick the player from **Give to player…** in the sheet's header. The character stays in the campaign with its art, the GM keeps edit access until the player switches it off, and the player gets the sheet and any of the GM's private content the character uses
- When the catalogue has a newer version of a sheet you installed, the Characters page says so and **Update all** installs every update at once. **Manage sheets** and **Browse sheets** offer an **Update** button for each sheet
- Character sheets can ship a second layout for phones, with its own stylesheet. On a phone-sized screen the sheet switches to it, and back again when you rotate to a wider view. Paste one in the new **Mobile layout** and **Mobile styles** boxes, or install a catalogue sheet that includes one
- Grimoire can keep your Grimoire Codex DB collection in sync, so the site can show which books and systems you own and filter by them. Turn on **Keep my Grimoire Codex DB collection in sync** in the Grimoire Codex DB settings (or set `GRIMOIRE_CODEX_DB_SYNC_COLLECTION`): linking a book or system marks it as owned, unlinking takes the mark back, and **Sync collection now** catches books deleted from the library. Off by default
- The OPDS feed can be split into pages for e-readers that struggle with a large library: add `?page_size=100` to the end of the feed URL and every list of books arrives 100 at a time, with links to the next and previous pages. Without it the feed is unchanged
- A book's language is filled in from `dc:language` in its `.opf` sidecar when it is added, and by a metadata refresh scan, the same as its other OPF fields
- Scanned books are read in their own language: OCR reads a book in the language its Language field, its `.opf` sidecar or the PDF itself names first, followed by `OCR_LANGUAGES`, when that language's data file is installed. A German book in a library set to `eng` is read with `deu+eng`
- `OCR_MIN_TEXT_COVERAGE` sets how much of a PDF its own text must cover before it counts as a text book (default `0.5`); `0` only reads books with no text at all with OCR, as before
- `OCR_MIN_PAGE_CHARS` sets how many characters a page must carry to count as a page of text (default `100`), so a running header on its own no longer passes for a text layer; `0` counts any text at all, as before
- `RENDER_QUEUE_LIMIT` caps how many book pages may be rendering or waiting to render at once (default `16`). Past it, the reader is told to try again shortly and does so by itself

### Changed

- `TRUSTED_PROXIES` now defaults to the same host and Docker's default networks only (`127.0.0.0/8,::1,172.16.0.0/12`); 1.9 also trusted `10.0.0.0/8`, `192.168.0.0/16` and `fc00::/7`. If your reverse proxy reaches Grimoire from another machine on your LAN, a Kubernetes, Swarm or Podman network, a Docker network in the `192.168` pool, or Tailscale over IPv6, add its address to `TRUSTED_PROXIES` when you upgrade. Until you do, everyone behind it shares one sign-in rate limit, Active Sessions shows the proxy's address, and sign-in cookies are marked secure only if `BASE_URL` starts with `https://`. Grimoire logs a hint naming the proxy's address
- Add-on scripts need approving once more after upgrading. An approval now covers the exact script and the environment variables it reads, so a script edited on disk, or an update that changes either, asks again; an update that leaves both alone keeps its approval. The approval dialog and each installed add-on's card list the environment variables the script reads
- Changing `SECRET_KEY` now also ends every guest invite code, as it already ends sessions, feed URLs and share links. After changing it, regenerate each guest's code from the campaign's guest list. Codes already handed out keep working through the upgrade
- A PDF is read with OCR when its own text covers less than half its pages, or its pages carry only a running header, rather than only when it has no text at all. Books added or re-indexed after upgrading may take longer to scan; books already in the library keep their text until you choose **Re-OCR**. Set `OCR_MIN_TEXT_COVERAGE` and `OCR_MIN_PAGE_CHARS` to `0` to keep the old behaviour
- Grimoire's first load downloads about a fifth as much JavaScript: each page and each language other than English is fetched the first time it is opened, rather than all of them up front

### Fixed

- Deleting, unindexing, moving or renaming a folder in the file manager no longer touches the books, folder tags or naming patterns of a folder whose name differs only by case (`core` and `Core`), or matches it with an `_` or `%` in place of another character. Deleting an empty `core` folder used to delete the records of every book in `Core`, losing their tags, favourites, bookmarks, reading progress and campaign links
- Merging duplicates with "delete files" on no longer deletes the merged copies' files if saving the merge fails, which used to leave them listed in the library with nothing on disk
- Renaming, moving or uploading into a library folder Grimoire doesn't have permission to write to no longer says the library is mounted read-only. It names the folder and the user Grimoire runs as, and points to `PUID`/`PGID`; a library that really is mounted read-only still says so
- Grimoire stays root at start-up when the user it would switch to can't write to folders inside the library, not just the library folder itself, so moving and renaming keep working after updating from a version that ran as root
- On NAS filesystems that refuse writes a permission check allows, Grimoire no longer switches to a user that can't write to the data folder and then fails to start; it tests the data folder with a real write and stays root if that fails
- A full rescan after a large library reorganisation no longer sits at 100% for hours while it removes the systems whose folders are gone, and no longer locks you out while it does: logins and session refreshes keep working, and the rescan shows its progress through checking for missing files and removing old systems
- Cleaning up a library with thousands of missing books is much faster, and no longer holds the database for the whole run
- A full rescan removes a game in a shelf or system family that was left empty by moving or renaming its files with the file manager, instead of leaving it listed with 0 books until the scheduled cleanup ran
- A library scan that finds the database busy, for example while a backup or another worker is writing, skips that file cleanly and carries on rather than risking an error or a change saved after it was reported as rolled back
- Stopping a duplicate scan works when Grimoire runs several workers without Valkey, and a second scan can no longer start on another worker while one is running
- A scanned book carrying a few pages of real text, such as a digitally-set cover or a bundled web enhancement, is read with OCR instead of being left mostly unsearchable
- A scan with its chapter title stamped on every page is read with OCR, instead of being left searchable only by its headers
- Reading a book with OCR keeps the pages that already had their own text in search, instead of dropping them
- A book that is mostly full-page art, such as a map pack, isn't read with OCR just because its pictures carry no text: a few of its pages are sampled first, and it keeps its own text if they read like artwork
- **Re-OCR** appears in the actions menu of a scanned book with only a few pages of text, so books already in the library can be read in full
- A book asked to be re-read with OCR while another book is being read is no longer left waiting until a restart or the next scan
- Opening a large book or zooming in deeply no longer stalls the rest of Grimoire for half a minute or fails other requests with server errors
- Opening a book that has been removed, or that the server can't load, says so instead of showing a spinner forever
- A page that fails to display shows a "Something went wrong" panel with Reload and Back buttons instead of a blank screen, and the sidebar keeps working so you can move on
- Clicking quickly from one campaign note to another no longer leaves the first note on screen under the second's name, where editing it changed the wrong note
- A long system name on a library card no longer breaks in the middle of a word when the 18+ and book-count badges sit beside it: the badges move below the name instead
- A map whose file is replaced shows the new image the next time it is opened, instead of the copy the browser kept from before
- Books that belong to no game system no longer vanish from players' and GMs' book lists, search and OPDS feeds once any system is restricted to GMs or admins
- The campaigns page and the admin user list no longer slow down as campaigns, members and users are added
- **Update all** and the update badge no longer replace an add-on you placed by hand with an index add-on that happens to share its id, and an add-on installed from one source is no longer updated from another
- Updating a script add-on whose script is unchanged keeps its approval, so it keeps working instead of waiting to be approved again
- **Fetch metadata** on an EPUB with a damaged compressed file inside reports that it has no file metadata instead of failing
- **Sync collection now** reports an unexpected answer from Grimoire Codex DB as a connection problem instead of failing
- An OPDS feed URL with an impossibly large `page` is refused instead of failing
- The API schema at `/api/openapi.json` no longer gives the share-link and calendar-feed routes two operations with the same id, so API client generators and the docs page's "Try it out" work for them, and their ids no longer change between restarts

## [1.9.2] - 2026-10-23

### Added

- Sending a book or system to Grimoire Codex DB compares it with Grimoire Codex DB first and ticks the fields that differ, showing both values, so a correction is one click
- The cover can be sent along: a book's first page, rendered sharper than its library thumbnail, or a system's cover art. It is ticked when Grimoire Codex DB has none
- Pick the scraper a record's data came from as its source. Grimoire fills in the record's page on that site and credits the description and tags to it on Grimoire Codex DB
- A v2 OPDS feed lists each game system as its own category, next to All Books. Choose v1 or v2 from the Feed version dropdown under Settings → Connections → OPDS Feed; the original v1 URL keeps working unchanged for apps already using it
- Search Settings from any page of it: press `/` or Ctrl/⌘K, type what you're after ("SSO", "dark mode", "backups") and go straight to it
- Every setting has its own link, such as `/settings/backups#backup-schedule`, that opens its group, scrolls to it and highlights it
- Admins land on an Overview of the server: scanning and watching, the last backup, how people sign in, users and guests, and add-on updates, each linked to its settings
- Settings asks before you leave a page with changes you haven't saved
- Fetch metadata can read a book's own file: **File metadata** offers the title, authors, description, tags, language, date and ISBN written into a PDF, an EPUB, or a comic's `ComicInfo.xml`, with no add-on or internet connection needed

### Changed

- Settings is reorganised into areas listed down the side: **You** (Account, Preferences, Connections) for everyone, and **Server** (Overview, People, Access & sharing, Sign-in, Library, Metadata, Add-ons, Sidebar, Backups, Logs) for admins. Each setting now has one home, and old links such as `/settings/maintenance` still land in the right place
- Long lists such as genres and licences start closed, single sign-on's detailed fields appear once it is turned on, and the area list becomes a dropdown on phones so the current page is always visible
- Database Cleanup shows how many records it would remove and asks before removing them. It refuses, and the cleanup after a scheduled rescan skips, when the library folder is missing or empty, as an unmounted network share would be
- Password sign-in can't be turned off until single sign-on is set up, and single sign-on can't be turned off while password sign-in is off, so no one can be locked out

### Fixed

- A sign-in or sidebar setting that fails to save goes back to its previous value instead of showing a change that never happened
- Script add-ons that need an API token from the server's environment, such as `BGG_API_TOKEN` for the RPGGeek scrapers, receive it. An add-on names the variables it needs, and Grimoire's own credentials are still withheld
- A book whose game system is not in Grimoire Codex DB yet can be sent: choose the matching Grimoire Codex DB system, or send the system along with it
- New books and systems no longer need a note before they can be sent; a source link does the job, and Grimoire Codex DB asks only accounts it does not trust yet
- Collapse All and Expand All on a system's page reach its subfolders too, and Collapse All stays available while any subfolder is open
- A replaced character portrait shows the new picture straight away instead of the cached old one

## [1.9.1] - 2026-10-22

### Added

- Grimoire watches the library and picks up added, renamed, moved or deleted files within seconds, without a rescan. Network shares are checked on a timer. Set under Settings → Maintenance → Watch for Changes
- Merge duplicates in one step: the copy you keep takes the others' metadata, tags, bookmarks, favourites, campaign links and share links, and the files stay on disk unless you delete them
- Admins can merge copies selected in any list, and the duplicates page reviews a group at a time, works from the keyboard, and merges every byte-identical group at once
- Folder naming patterns under Settings → Metadata read a book's title, publisher, version and year from its filename, and can re-title or rename existing books
- Variant filename rules teach duplicate detection your own markers, such as `GL_` for gridless
- The users list shows when each person was last active, and Settings → Logs can be filtered by user
- Private add-on sources, with an access token per source
- The reader zooms up to 800% and keeps your zoom when you turn the page
- **Join pages** shows a spread as one seamless image, for maps printed across two pages
- The reader shows the book's game system as a link to its page
- Character sheets can hold more pictures than the portrait, and a character's art can be viewed large and reframed
- Players can let their campaign's GM edit their character
- A campaign's page lists its characters by player, with **Add character** to bring one of yours
- Tick a folder when linking campaign resources to select everything in it
- Password rules for new passwords: at least 12 characters, or 8 for share links, and no common passwords. Existing passwords keep working
- Failed sign-ins are limited per account as well as per address (`ACCOUNT_RATE_LIMIT`)
- `TRUSTED_PROXIES` names the reverse proxies whose `X-Forwarded-For` is trusted; the default covers the same host, Docker network and LAN
- Book pages render in a separate process, so a damaged PDF fails one page instead of crashing Grimoire (`RENDER_WORKERS`)
- `STARTUP_SCAN=false` skips the scan on start-up, for very large libraries
- Docker images are also published to `ghcr.io/hunter-read/grimoire`

### Changed

- **Check your single sign-on group names before upgrading.** With a Groups Claim set, only groups named exactly `admin`, `gm` and `player` grant roles; set other names under Settings → Authentication or with `OIDC_ADMIN_GROUP`, `OIDC_GM_GROUP` and `OIDC_PLAYER_GROUP`
- **Check your `SECRET_KEY` before upgrading.** A key copied from the old docs or compose files, or the install guide's placeholder, stops Grimoire starting. Replace it with the output of `openssl rand -hex 32`, or remove it to have one generated
- **Scripts that change things must send the `Authorization` header or an API key.** The session cookie only counts for viewing and downloading, and `?token=` is no longer accepted
- **The example compose files give Valkey a password.** If you use one, add `--requirepass` to your Valkey service and the password to `VALKEY_URL`
- Grimoire uses about half the memory, around 250 MB once scanned. The image now runs one worker, so change `WORKERS=2` from an older compose file to `1`
- Book pages open faster from campaign notes and search results
- Replacing several books' files back to back no longer fails while one re-indexes
- New and updated containers start faster
- Single sign-on only links accounts not yet linked to a provider, never links an admin by username, and no longer offers HS256
- Passwords, emails, roles, sign-in settings, add-on sources and guest codes can't be changed with an API key
- Explicit content turned off by an admin or OIDC can't be turned back on by the user, and explicit items are hidden from search
- Role changes, deleted accounts and signed-out devices take effect straight away
- Usernames are unique regardless of case
- Users seeded from `users.json` follow the password rules, and the file is renamed `users.json.imported` afterwards
- The MCP server runs on the official MCP SDK, supports newer protocol revisions, and only answers on known hosts (`MCP_ALLOWED_HOSTS`). Wiki pages an assistant writes are always private
- The interactive API docs need a signed-in account unless `API_DOCS=public`
- Image exports are capped at 250 megapixels
- Add-on scripts no longer see Grimoire's credentials
- Updated to React 19, Pillow 13.0 and FFmpeg 8.1.3, along with FastAPI, Pydantic and Uvicorn. Passwords are hashed with bcrypt directly instead of passlib, and stored passwords keep working. Running from source needs Node 22
- For contributors: the frontend is moving to TypeScript, the models use typed `Mapped[...]` columns with full mypy checks, and CI checks the migrations against the models

### Fixed

- Renaming a system's folder keeps the system and its books instead of leaving an empty shelf, and deleting one removes it cleanly
- **Stop** reaches the startup scan with several workers, and stops OCR after the books in progress
- Renaming a file to change only its capitalisation failed on macOS and Windows
- Usernames such as `Émile` can sign in again
- Deleting users and campaigns and merging guests either finishes or changes nothing, and a guest in several campaigns is kept until none are left
- Deleting a campaign hands its characters back to their players
- Two people reading the same book could crash the server
- Grimoire took about two minutes to start when Valkey couldn't be reached
- **Copy metadata** on the duplicate comparison page never appeared
- Gallery filters closed after every change, and fast typing in search lost characters
- Setting a player's availability on a GM-run campaign failed
- OPDS covers didn't load in e-readers, and some tags broke the feed
- Reader search snippets showed HTML entities such as `&amp;`
- The campaign resource picker showed a translation key and offered sections hidden in Settings
- Downloads named with an emoji or non-Latin characters failed
- Backups now include character portraits, and deleting a character removes its art
- A joined spread export could show a faint line down the middle
- The "Update available" banner flashed for a dismissed version
- Single sign-on sessions show their sign-in address and finish only in the browser that started them
- Players no longer see a campaign's game system if they can't see that system
- Malformed or oversized input gets a clear error instead of a server error

### Security

- Grimoire no longer runs as root in the container; existing installs need no changes, and `PUID`/`PGID` choose the user
- Feed and share-link tokens are stored hashed and encrypted, so a leaked backup doesn't hand out working links
- Backups contain only live data, not deleted rows
- Image uploads are checked by content and limited to PNG, JPEG, WebP and GIF
- The custom login message is cleaned with a real HTML parser, and unknown usernames take as long to reject as wrong passwords
- Calibre `.opf` sidecars are parsed without entity declarations
- The Valkey password no longer appears in the log
- The image build verifies the FFmpeg source and pins its base images

## [1.9.0] - 2026-10-15

### Added

- An MCP server lets AI assistants such as Claude Code search your library, read pages and campaign notes, and cite the book and page, limited to what their API key allows. Off unless `MCP_ENABLED=true`
- Assistants can bookmark pages, tag books and write private wiki pages when asked, but never change or delete what's there
- Ready-made assistant prompts for session prep and rules questions
- Share links: a public, revocable link to a book, map, token, audio track or 3D model, with optional expiry and password and a direct file address for VTTs and Discord
- Manage your share links under Settings → Account → Sharing; admins choose who may create them, and `SHARE_LINKS_ENABLED=false` turns them off
- Set a map up for OTFBM, the battle map renderer behind Avrae's `!map` on Discord
- Character importers for Forge Steel, Pathbuilder 2e, D&D Beyond and DiceCloud build the character on the right sheet, installing it if needed (thanks @ianfhunter)
- `.m4b` audiobooks, with chapter navigation for `.m4b`, `.m4a` and chaptered MP3 files
- Audio tracks are named by their tags and play in album order
- Admins can style the OIDC sign-in button to match their provider
- Magazines & Zines is a built-in book category
- Export from the reader (`e`): a page range as PDF or images, or cut-outs of maps, cards and round tokens. Also in the PDF map viewer
- Admins can save an export straight into a library folder
- Grimoire Codex DB as a metadata source, behind `GRIMOIRE_CODEX_DB_API_TOKEN`, and GMs can submit books, systems and corrections to it
- Fetch metadata from the reader's details panel
- Name the main version of a family, such as Gridless, and duplicate review pre-fills version names from filenames
- Character sheets can let you type a homebrew class, species or background (thanks @ianfhunter)

### Changed

- Map, token, audio and model pages keep Favorite, Add to campaign and Share in a ⋮ menu
- The Campaigns list on the Users page starts collapsed

### Fixed

- Titles, artists and albums tagged in WAV and AIFF files are read
- Admins see Move, Rename and Delete in the reader's ⋮ menu
- A file or folder name that isn't valid UTF-8 is skipped instead of failing the whole scan, and shows greyed out in the file manager
- System descriptions keep their paragraph breaks, and long ones collapse behind Read more

### Security

- SSO sign-in only returns you to a page on your own Grimoire

## [1.8.0] - 2026-10-08

### Added

- Rescan and File manager buttons on every Settings tab, with scan progress and a stop button
- Upload with `on_conflict=replace` to swap in a corrected file for a book and keep its tags, metadata, bookmarks, and favorites
- Character sheets: install a sheet for your game from the community catalogue, or paste your own, and build characters on it
- Ten sheets in the catalogue: D&D 5e (2024), Draw Steel, Pathfinder 2e and 1e, Call of Cthulhu 7e, Traveller, Cosmere RPG, Dungeon Crawler Carl, Cairn, and Basic Fantasy
- Sheets work out modifiers, saves and totals as you type, and any calculated value can be overridden
- Picking a class, background or species fills in what it grants, and changing the pick takes it back off
- Content packs add a searchable catalogue of spells, classes and feats; packs for the D&D 5e SRD, Draw Steel, and Pathfinder Player Core are available
- Rulesets give each campaign its own content and house rules, edited by its GM
- Put a character in a campaign you run, a personal campaign, or one you've joined, so the table can read the sheet
- Keep several characters in one campaign, and mark one retired or dead instead of deleting it
- Character art, and export or import of a character as a self-contained file
- A guide and full reference for writing your own sheets and content packs, in the community add-ons repository
- Items added in the last week carry a "New" badge, and books can be sorted by date added or filtered to recent additions
- More category folder names: `Players`, `GMs` and `Game Masters` hold core rulebooks, `Sheets` holds character sheets, `Sources` holds supplements, and `Unofficial` holds homebrew

### Changed

- Groups with more than 25 items open collapsed; your own open/close choices are kept
- Large libraries load as you scroll: a system's books, the map, token, audio and model galleries, and tag pages fetch one page at a time from the server

### Fixed

- A fully zoomed-out book page fits above the phone's bottom navigation bar
- Game system headers show up to three links, with the rest in a "More" menu
- A rescan shows as running on every rescan button at once
- Expanding a folder in the map, token or audio galleries keeps your place instead of jumping to the top of the page
- Clicking a tag in a system's book list opens the Tags page instead of the book
- Guests see only what their campaign shares with them
- Guest invite codes are visible only to the campaign's GM
- Copying a blank character sheet is limited to sheets the member can open
- A scan stuck at "running" after a restart or crash can be cleared with **Stop**
- A PDF's table of contents still shows when one bookmark points past the last page
- A book whose file got shorter opens on its last page instead of a page that no longer exists
- Links and formatting inside a `||GM secret||` in campaign notes render correctly, and paragraphs in notes keep their spacing

## [1.7.3] - 2026-10-01

### Added

- Personal API keys with per-area access levels, for scripts and tools like Homepage or grimoire-cli
- Admins control who may use API keys, can revoke any key, and can turn keys off with `API_KEYS_ENABLED=false`
- `MAX_IMAGE_PIXELS` raises the size limit so very large images get thumbnails
- Right-click a book to open its actions menu
- Add or remove a book from favorites in its actions menu
- `CORS_ALLOWED_ORIGINS` lets listed origins call the API from the browser

### Changed

- The stats API key moved to Settings → Account → API Keys

### Fixed

- Rescanning a replaced book records the new file size
- The back button in a nested container returns to its parent container
- Collections like One Page RPGs get search, sort, filters, presets, and multi-select
- Moved books stay in full-text search

### Security

- API keys are shown once, stored hashed, can expire, and record last use
- Repeated wrong API keys are rate limited

## [1.7.2] - 2026-09-24

### Added

- Italian (it-IT) localization
- Swedish (sv-SE) localization
- Link to the documentation site from the About dialog
- Open a book's details in one click from its row
- Choose whether folders sort before books or among them by name
- Product code (SKU) field, searchable, sortable, and filterable

### Changed

- Importing campaign notes from a folder or zip keeps the folder structure
- Bulk metadata matching steps through each item in one dialog

### Fixed

- Non-Docker installs report their real version in the About dialog
- Keyboard focus returns to the file list after a dialog closes
- File manager hides upload and new folder at the library root
- Large media galleries use far less memory and scroll smoothly
- Ungrouped galleries load in display order
- Renamed maps and tokens keep their thumbnails; missing ones are rebuilt on the next scan
- Quoted searches match the exact phrase
- The reader's zoom controls no longer shift under the cursor
- Folders in book lists sort consistently at every level
- Row action menus stay inside the window
- Reader panel controls are back on phones; better mobile header bar
- Faster OCR for scanned books, with no pages dropped from search
- A trackpad swipe in the reader turns one page
- The Token Editor's active tab has readable text
- Editor button labels stay inside their buttons in the media galleries

## [1.7.1] - 2026-09-16

### Added

- Per-page OCR timeout is configurable, and pages skipped by it are surfaced

### Fixed

- Upgrades from a pre-Alembic install no longer skip every post-baseline migration
- Universal VTT downloads keep their filename

## [1.7.0] - 2026-09-15

### Added

- Release changelog is browsable in the About dialog, one expandable section per version
- Token editor for making VTT tokens from any image, including Grimoire library assets
- Universal VTT map editor for adding walls, doors, and lights to an image
- Process umask can be set from a `UMASK` environment variable

### Changed

- Token, audio, and model detail views step through their folder
- Maps, tokens, audio tracks, and models can be favorited from their detail view
- Redesign add-on install dialog to surface changelogs and source code
- Filter tags with AND/OR/NOT groups, and align genre and dice filters
- Allow plugin/theme/note installs from multiple sources

### Fixed

- Tags containing a slash can be edited and deleted
- A book stays on its own system when renamed inside a container
- Offer folder markers only where the scanner reads them

## [1.6.2] - 2026-09-10

3D model support: create a `models` folder in your library and Grimoire indexes your STLs alongside books, maps, tokens, and audio.

### Added

- Soundboard manager for one-shot sounds played over the audio queue
- 3D model support as a first-class library category
- Named playlists and soundboards can be saved and reloaded
- Whole-library size statistic
- Image map export to Universal VTT
- Download from the tag browser at every level
- Keyboard navigation for the library file manager

### Changed

- Duplicate manager has better scan defaults and clearer version labels
- Thumbnails for animated maps no longer inflate the base image
- Map and token galleries load noticeably faster on large libraries

### Fixed

- File manager touch gestures and accessibility on mobile
- File manager menu matches the current page and opens at the library root
- Map version handling no longer blocks thumbnail generation
- A duplicate scan stuck at 0% after a crash or restart now recovers
- Special collections left stranded after their folder was deleted are cleared
- Systems nested in a container get every category folder and keep their system on rename
- A book keeps its cover when the title was edited before a move

## [1.6.1] - 2026-09-03

### Added

- Book and map versions are surfaced and manageable throughout the UI
- Search by book title and field-scoped search

### Changed

- Duplicate-manager version kinds are now scoped per collection

### Fixed

- Non-authors could not save wiki pages they had permission to edit
- 500 error when deleting or moving maps with thumbnails
- Thumbnails are preserved when a book, map, or token is moved
- Category moves stay inside the system folder under a container
- Faster map viewing, plus thumbnail support for video, UVTT, and VTT files

### Security

- Sidecar files are no longer written owner-only and now respect `UMASK`
- Dismissed duplicates are viewable again

## [1.6.0] - 2026-08-27

Library management is the headline: an in-app file manager for creating folders, uploading, moving, and renaming files, sidecar metadata, and duplicate detection. Plus per-user themes, including light mode and community-authored themes.

### ⚠ Breaking

- Grimoire now fails closed on a missing `SECRET_KEY`. Set it or the application will not start.
- Library management needs write access to the library; read-only mounts still work with it disabled.

### Added

- Library file manager and duplicate file detection pages
- Per-user colour themes, including light mode and downloadable community themes
- Metadata export as OPF, NFO, and JSON sidecars
- Role-based access restrictions on books
- Campaign schedule export to ICS or calendar subscription
- Support for EPUB, DjVu, text, and comic book formats
- Images can be set from existing assets, the clipboard, or an upload

### Changed

- Filters support "any" and "none" matching
- Decluttered the book reader toolbar
- Campaign note export formats consolidated behind a single button
- Replaced and moved library files are detected by content hash
- OIDC state store and JWKS cache backed by Valkey
- OpenAPI response models added to every endpoint

### Fixed

- Bulk edit no longer refetches metadata; cover picker layout shift resolved
- Book covers render correctly on the details view
- `.grimoireignore` is applied when enumerating system folders
- A note template can be applied to an already-open page editor
- Permission behaviour for campaign notes
- Cancelled or failed scans no longer leave systems unregistered
- Campaigns page mobile layout; campaign invite list overflowing the members card
- Guests can open public campaign resources
- Script-backed add-ons can declare search without ranking fields
- ISBN import from OPF sidecars is properly scoped

### Security

- Refresh tokens and revocable sessions

### Documentation

- FAQ section on configuring OIDC with Google (thanks @DRebd)

## [1.5.6] - 2026-08-10

### Added

- Campaign note templates, with support for creating, downloading, and importing [community add-ons](https://github.com/grimoire-codex/community-add-ons)
- Campaigns can be archived or converted to GM campaigns

### Changed

- Campaign page linking: autocomplete, subpage references, and shared page name handling
- Wiki page list scrolls independently of the note and can be resized
- Group embed picker content is organised by category with a category toggle
- Smaller Docker image and faster multi-arch builds

### Fixed

- Wiki page editor fills the viewport height; book embeds show the book title rather than "Book"
- Post-rescan cleanup no longer deletes container systems
- PDF render memory reclaimed; reader and Valkey page caches are now bounded
- In-system search no longer persists across fresh navigations
- Filter/sort bar mobile behaviour; child-system grids use the system view mode
- Embed picker page input is focused when "at page" is clicked
- Now-playing indicator in the audio list view
- Middle click opens cards and chips in a new tab (thanks @strass)
- Parent-system cover on favorites; clearer container marking
- Selection is kept after bulk edits and tag applies
- Scroll position is restored when returning via in-app Back buttons

## [1.5.5] - 2026-08-07

### Added

- Metadata scraping from external sources via the add-on architecture
- One Page RPG supercategory and parent system directory support
- Zoom controls in the document reader

### Changed

- Improved campaign note icons

### Fixed

- List item indentation in campaigns
- Bulk edit modal category editing and apply-to-all; general bulk tagging improvements
- Duplicate cancel multi-select button replaced with a sticky filter/sort/select bar
- Campaign resource picker only showed a fraction of the library
- `FOREIGN KEY constraint failed` on campaign and user deletion
- `/api/openapi.json` returned 500 with `OPDS_ENABLED=true` on an empty library
- "Add to campaign" now appears correctly in the book actions menu

## [1.5.4] - 2026-07-30

Tags reworked: a single tag can now span books, maps, tokens, and audio, with a dedicated page to view them together.

### Added

- Dedicated tags page with cross-content-type linking
- Expanded metadata for books and systems
- Saved filters and default filtered views

### Changed

- Improved sorting and filtering across all content types

### Fixed

- Individual rescan and re-OCR now shown for all indexed books
- Special characters in campaign wiki links are preserved

## [1.5.3] - 2026-07-24

### Added

- Per-book re-scan and re-index action; row actions consolidated into a menu
- `.grimoireignore` file support
- `TZ` environment variable
- Option to disable default book categorization

### Fixed

- Case-insensitive top-level library folders
- GM secrets preserved when a player edits a shared wiki note
- Media images lazy-loaded, fixing the library thumbnail request storm
- Campaign resource linking
- PDF maps display using the same PDF viewer as books

### Security

- FTS5 search snippet source text is escaped, preventing stored HTML injection

## [1.5.2] - 2026-07-20

Recommended upgrade for anyone on 1.5.0–1.5.1 with guest access enabled.

### Fixed

- Usernames are case-insensitive at login
- OCR hardened against unexpected exceptions
- Stats endpoint no longer counts system-agnostic as a system
- Audio is cleaned up by the database cleanup operation and included in scan status
- Improved scan, index, and OCR logging

### Security

- Guest user permissions corrected
- Media is authenticated via an HttpOnly cookie instead of a `?token=` URL parameter

## [1.5.1] - 2026-07-14

### Added

- "Show password" button for username/password logins
- Play button on audio subfolders

### Fixed

- OCR deferred to a resumable background queue, configurable via environment variables

## [1.5.0] - 2026-07-13

Audio support: add audio to your library, play it in-app, and build playlists so you can keep your eyes on the table.

### Added

- Audio management and playback with playlists
- Guest access to campaigns
- Scoped rescan and sidecar metadata refresh
- Bulk actions and tag filtering for game systems
- In-process OCR for image-only PDFs
- Banner to accept or decline pending campaign invites
- Archive files are displayed and served
- Prev/next navigation between maps in a folder
- Container `HEALTHCHECK`; build toolchain moved out of the runtime image

### Changed

- Reworked character sheet creation from template
- Reworked Settings → Users page
- Book editor Category is now an editable combobox
- Improved performance and caching

### Fixed

- Calibre "Unknown" author is ignored in `.opf` files
- Better error handling in the indexer
- Raw PDF viewer works in Firefox
- A range of mobile improvements

## [1.4.1] - 2026-07-07

### Fixed

- Category keywords match on whole tokens rather than substrings
- Docker entrypoint respects the `WORKERS` env var for the uvicorn worker count (thanks @fesxj)

## [1.4.0] - 2026-06-18

Campaigns reworked: expanded notes and a single consolidated campaign overview page.

> **Note:** this release includes an irreversible database migration. Back up your data directory before upgrading.

### Added

- Card, compact, and list views, saved per user
- Multiselect mode: add tags, add to campaign, and bulk edit books
- Collapsible sidebar and collapsible Recently Opened Books section
- Spread offset toggle in the reader
- Calibre per-book-folder OPF metadata support

### Changed

- Campaigns significantly reworked, with expanded notes functionality and a single overview page
- Reader toolbar extracted into its own component

### Fixed

- Back button exits the reader in one click; search state restored on back navigation
- Recently read close button styling
- System-agnostic books sort to the top of the Library view

### Documentation

- File management guide and Docker Compose examples
- Documentation portal at https://grimoirecodex.org

## [1.3.2] - 2026-05-21

### Fixed

- Configured groups and permissions claim names are requested as OIDC scopes

## [1.3.1] - 2026-05-20

### Fixed

- `users.hashed_password` migrated to nullable so OIDC user creation works

## [1.3.0] - 2026-05-18

### Added

- OpenID Connect authentication and an email field on users
- System Agnostic parent folder support
- Scheduled database cleanup as part of scheduled rescan
- Tag export under Settings → Maintenance
- Search filters, grouped results, and a favorites-only filter
- Tag autocomplete, keyboard shortcut overlay, and reading improvements (thanks @KrapfalAT)

### Fixed

- Tags normalized to lowercase across all write paths and existing data
- Admin user deletion blocked by foreign key constraints
- Ungrouped items displayed above grouped folder sections
- Safer database cleanup during scans and on hung mounts
- Thumbnail 404 after a book rename
- Image files within books are viewable
- Image-only PDFs are no longer marked as index failed
- Env table rendering in the README (thanks @joshgamache)

## [1.2.1] - 2026-04-16

### Added

- German localisation with a dynamic language switcher in settings (thanks @KrapfalAT)
- French localisation
- Version update notifications and an About modal

### Fixed

- Region added to localization
- `navigator.language` used as a fallback, plus a dropdown for language selection
- `no-store` cache header on `index.html`; enhanced PWA manifest

### Documentation

- Updated Docker documentation in the README

## [1.2.0] - 2026-04-15

### Added

- i18n localization support
- OPDS catalog support
- Books can be grouped into collapsible subfolders within any category

### Changed

- Scroll position and folder expand/collapse state persist across navigation

### Fixed

- Reader back button returns to the last read page before a ToC or bookmark jump

## [1.1.2] - 2026-04-14

### Added

- Reading progress and recently opened books (thanks @KrapfalAT)
- Tag support for library books (thanks @KrapfalAT)
- Archive download with a format picker modal for systems, maps, and tokens
- Book sorting, reader keyboard shortcuts, and a favorite indicator (thanks @KrapfalAT)
- Admins can set a new password for any other user in user management settings

### Fixed

- Infinite scan loop when a file hung thumbnail generation
- `is_missing` flag tracks library items whose files no longer exist on disk

## [1.1.1] - 2026-04-12

### Added

- Filter and collapse/expand toolbar in the library view (thanks @rauchmo)
- arm64/v8 builds in the GitHub Actions release pipeline

### Fixed

- Improved logging and indexer locking behaviour
- GMs can set player status in schedules
- Search bar and toolbar buttons on mobile
- Bulk tag toolbar on both mobile and desktop

## [1.1.0] - 2026-04-10

### Added

- Scan cancellation
- Log viewer in the settings page

### Fixed

- Roles in sync endpoints correctly reflect the UI

## [1.0.1] - 2026-04-10

### Fixed

- A hung file no longer stalls the library scan; failed books are now listed

## [1.0.0] - 2026-04-06

Initial release. A self-hosted library manager for your TTRPG PDFs, battlemaps, and tokens.

### Added

- Self-hosted PDF library with sharing for your whole group
- Built-in mobile-friendly PDF reader with page-by-page rendering, available as a PWA
- Full-text search across every page of every book
- Automatic organization: drop files into folders and Grimoire infers game system and category
- Campaign tracker with session notes, player invitations, linked resources, and recurring schedules
- Map and token gallery with browsing and tagging, linkable to campaigns
- Per-user bookmarks and favorites
- Explicit content controls with per-user opt-in
- Docker-first deployment

[Unreleased]: https://github.com/hunter-read/grimoire/compare/v1.11.1...HEAD
[1.11.1]: https://github.com/hunter-read/grimoire/compare/v1.11.0...v1.11.1
[1.11.0]: https://github.com/hunter-read/grimoire/compare/v1.10.2...v1.11.0
[1.10.2]: https://github.com/hunter-read/grimoire/compare/v1.10.1...v1.10.2
[1.10.1]: https://github.com/hunter-read/grimoire/compare/v1.10.0...v1.10.1
[1.10.0]: https://github.com/hunter-read/grimoire/compare/v1.9.2...v1.10.0
[1.9.2]: https://github.com/hunter-read/grimoire/compare/v1.9.1...v1.9.2
[1.9.1]: https://github.com/hunter-read/grimoire/compare/v1.9.0...v1.9.1
[1.9.0]: https://github.com/hunter-read/grimoire/compare/v1.8.0...v1.9.0
[1.8.0]: https://github.com/hunter-read/grimoire/compare/v1.7.3...v1.8.0
[1.7.3]: https://github.com/hunter-read/grimoire/compare/v1.7.2...v1.7.3
[1.7.2]: https://github.com/hunter-read/grimoire/compare/v1.7.1...v1.7.2
[1.7.1]: https://github.com/hunter-read/grimoire/compare/v1.7.0...v1.7.1
[1.7.0]: https://github.com/hunter-read/grimoire/compare/v1.6.2...v1.7.0
[1.6.2]: https://github.com/hunter-read/grimoire/compare/v1.6.1...v1.6.2
[1.6.1]: https://github.com/hunter-read/grimoire/compare/v1.6.0...v1.6.1
[1.6.0]: https://github.com/hunter-read/grimoire/compare/v1.5.6...v1.6.0
[1.5.6]: https://github.com/hunter-read/grimoire/compare/v1.5.5...v1.5.6
[1.5.5]: https://github.com/hunter-read/grimoire/compare/v1.5.4...v1.5.5
[1.5.4]: https://github.com/hunter-read/grimoire/compare/v1.5.3...v1.5.4
[1.5.3]: https://github.com/hunter-read/grimoire/compare/v1.5.2...v1.5.3
[1.5.2]: https://github.com/hunter-read/grimoire/compare/v1.5.1...v1.5.2
[1.5.1]: https://github.com/hunter-read/grimoire/compare/v1.5.0...v1.5.1
[1.5.0]: https://github.com/hunter-read/grimoire/compare/v1.4.1...v1.5.0
[1.4.1]: https://github.com/hunter-read/grimoire/compare/v1.4.0...v1.4.1
[1.4.0]: https://github.com/hunter-read/grimoire/compare/v1.3.2...v1.4.0
[1.3.2]: https://github.com/hunter-read/grimoire/compare/v1.3.1...v1.3.2
[1.3.1]: https://github.com/hunter-read/grimoire/compare/v1.3.0...v1.3.1
[1.3.0]: https://github.com/hunter-read/grimoire/compare/v1.2.1...v1.3.0
[1.2.1]: https://github.com/hunter-read/grimoire/compare/v1.2.0...v1.2.1
[1.2.0]: https://github.com/hunter-read/grimoire/compare/v1.1.2...v1.2.0
[1.1.2]: https://github.com/hunter-read/grimoire/compare/v1.1.1...v1.1.2
[1.1.1]: https://github.com/hunter-read/grimoire/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/hunter-read/grimoire/compare/v1.0.1...v1.1.0
[1.0.1]: https://github.com/hunter-read/grimoire/compare/v1.0.0...v1.0.1
[1.0.0]: https://github.com/hunter-read/grimoire/releases/tag/v1.0.0
