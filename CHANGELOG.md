# Changelog

All notable changes to Grimoire are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
Release candidates are omitted; their contents are rolled into the stable release that followed.

## [Unreleased]

### Added

- **A campaign can have several GMs.** Its owner makes any member a GM, who then runs the campaign with them
- A campaign can be handed over to one of its members, and the old owner stays on as a GM
- **Campaign labels**: Online, In-person, Play by Post, West Marches, Multi-GM, GM-less and Solo, as many as fit, with a filter on the campaigns list
- **Game sessions**: anyone in a campaign can propose one, players sign up for its seats, and a GM schedules it. Afterwards record who came, and let them write a report
- **Maps in notes can be revealed as the party explores**: a GM uncovers hexes or squares, and players see only those and the pins in them
- **Notes can be shared with all the GMs**, and `||@gms a secret like this||` inside a note is read by every GM
- Rosters, share lists, guest lists and the availability chart can be searched in a large group
- Send maps with their walls and lights, tokens, audio, wiki pages and characters to a virtual tabletop such as CozyVTT, using your own key for it
- **Open pages stay up to date by themselves**: campaign notes and character sheets show other people's changes as they are saved, and library pages offer to show what a scan found
- **Print a character sheet or save it as a PDF**, in portrait or landscape, with blanks to write on where a field is empty
- Share links for character portraits and campaign tokens, which always show the current picture
- An app connected over MCP can read your theme and its colors, to match how your Grimoire looks
- The desktop and mobile apps can sign in with single sign-on (OpenID Connect), once you say yes in the browser and with nothing to change at the provider. Set `OIDC_APP_SIGN_IN=false` to turn it off
- **Compendium entries link to each other**: a class lists its subclasses, features and spells, and each of them links back. Names in an entry open the entry they name, and it works with the content packs you already have
- Markdown (`.md`) books are shown formatted in the reader, with headings, lists and tables, and a table of contents made from the headings

### Changed

- A `||secret||` in a note is read only by the GM who wrote it, and each GM has a GM screen of their own
- **The GM screen is out of beta** and follows play live: players' hit points, pinned notes and changes made on your other devices appear within a moment
- Scan progress, duplicate scans and the log view are sent to open pages instead of being asked for every few seconds. Other apps can still poll the same endpoints
- Compendium pages are easier to read, with larger text, roomier lines and shorter line lengths
- Each Compendium entry now ends with the full credit of its own pack or ruleset, and other Compendium pages just list the packs and their licenses
- Character sheets with many formulas recalculate faster, as each formula is read once rather than on every update
- Lists and the app itself load faster without a reverse proxy, as Grimoire now compresses them itself. Set `COMPRESS_RESPONSES=false` to leave that to your proxy
- **Loading animations now suit the page**: a spell for the library, clashing swords for the armory, a map being charted, a d20 for campaigns and characters, d6s for armies and leagues, and their own for tokens, audio and models. Everything else turns the pages of a book
- Audio lists, the queue and the player load a small copy of each cover rather than the full-size picture
- Wiki diagrams load faster, and their labels can use simple formatting such as bold and italic
- Maps, Tokens, Audio and Models pages with hundreds of folders respond at once when you open a folder, expand them all or search
- A large Library or Armory no longer freezes when you clear a filter, search, re-sort or select systems, as only the cards on screen are drawn
- The Library and Armory load faster, and going back to them shows the grid straight away
- Favorited tags no longer slow down loading the app on a large library, and returning to the tab refreshes favorites at most once a minute
- The Tags page no longer stalls when you choose a tag, open a long category or change the filter on a library with thousands of tags
- System pages no longer ask for every book tag in the library just to spell their own shelf's tags
- Searching Maps, Tokens, Audio and Models waits for a pause in typing, or Enter, rather than searching again on every letter
- Searching page text is faster on a large library
- Common words such as "the" no longer slow a search down: they are ignored in page text unless you put them in quotes
- After a change of sign-in provider, an account still linked to the old one is no longer moved over by email or username: an admin first keeps or forgets the old links
- When two add-on sources offer the same add-on, the install dialog shows the script of the one you picked, and approves only that script
- Note titles are at most 255 characters. Longer ones you already have keep working until you rename them
- System and audio covers can have at most 40 megapixels, like book covers. A picture over 100 megapixels gets no Universal VTT export, nor a thumbnail if it isn't a JPEG, unless `MAX_IMAGE_PIXELS` allows it
- File and folder names can't contain line breaks, and a name you type can't gain invisible characters
- Someone who has explicit content turned off can no longer link an explicit map, token, track or model to a campaign
- An API key needs Read and write access to test a saved connector key, as the result is saved
- A note's session date has to be a date, when saving or importing one
- When an app's sign-in comes back in a different browser, the login page there says what to do, rather than the app
- A shared campaign token is always sent as a new PNG, at most 1024 pixels on its longer side
- An API key needs Read on the shared item's area to revoke or delete its link, and merging guests needs a signed-in session
- Apps built on the API now have to say when a campaign is opened, for sorting by last opened: reading one no longer counts

### Fixed

- With Valkey, scanned books being read when Grimoire restarts no longer stay stuck in the OCR queue for up to a day
- The browser's Back and Forward buttons follow the reader: after a jump from the contents, a bookmark or a search hit, Back returns to the page you left
- Text and Markdown books saved on Windows are split into pages again by the next scan, instead of staying one long unformatted page
- A search for a word that hundreds of tagged folders share, or for `NOT*`, `AND*` or `OR*`, no longer fails
- In select mode, focus no longer jumps to the add-tags box whenever the page updates, such as when a dialog opens or a card is selected
- Bulk editing systems from the Library or Armory no longer cuts their descriptions down to the few hundred characters the grid shows
- Bulk editing or tagging more than 1,000 items at once no longer fails; the selection is saved in batches
- Going from one system to another, such as back from a system to its container, no longer carries over the first system's search, grouping and filters
- A first OIDC sign-in no longer fails with a server error when the username it would get is already taken
- A malformed entry in `users.json` is skipped with a line in the log instead of stopping the server from starting
- Usernames seeded from `users.json` follow the same rules as names chosen in the app
- A large upload left running in the background no longer fails every remaining file with "Token expired"
- Moving or deleting library files no longer stops half-way when the change can't be saved
- A default saved filter set in the Library no longer applies in the Armory, or the other way round, for systems or for the books on a system's shelf
- A slow search that finishes late no longer replaces the results of a newer one, on the Search page or inside a system
- Approving or editing an app connected over MCP lists only the permissions that do something for it
- The desktop and mobile apps can sign in with an API key, which every server refused until now
- Marking a game system explicit now covers its books everywhere, and an `(nsfw)` container folder covers every system inside it
- A year, a date or a chosen cover can be cleared again when editing books and systems, one at a time or in bulk
- Removing a genre, family, license or other list entry that is in use now takes it off the systems and books that had it, and a genre takes those nested under it along
- Tags that only folders carry keep their spelling after a rescan
- Reloading a page while it renews your sign-in no longer signs you out
- A scan no longer skips a new system because something else was writing to the database
- EPUB and DjVu books have their contents, selectable text and search highlights in the reader, and only PDFs offer the browser's PDF mode
- Text documents in the reader keep their page in the address, turn one page at a time and open where a link points
- Escape closes the reader's open panel and its search box
- Tag, grid and virtual tabletop editors on maps, tokens, audio and models are offered only to those who can save them, and adding several tags in a row no longer loses any
- The rescan button is shown to admins only, and says so when a scan can't start
- Renaming a character also changes the name on sheets that have a name field of their own
- An archived or locked campaign no longer offers to add, edit or delete its notes, and its rulesets are read-only too
- Links after a code block in older notes show up as backlinks again
- Exporting a campaign's notes no longer fails when one has a very long title
- Importing from LegendKeeper no longer leaves backslashes in page titles and links
- Importing a damaged or mismatched character file says what is wrong with it instead of failing or leaving a character without a sheet
- Importing a very large character from another tool is much faster
- Cutting a large round piece out of a page at a high resolution is much faster
- Sending to another service gives up after 10 minutes if it never finishes answering
- A library folder that is also the backup folder keeps its files' owner when the container starts
- Dates for new games and schedules start on your own today, not the one in UTC
- An address the app doesn't have now says so instead of showing an empty page
- The Library and Armory start in the order chosen in Preferences
- Search counts 3D models in its total, and the settings page shows the campaign upload limits that are in force
- Exporting a ruleset saves a file, and the rulesets page no longer closes what you had open when it refreshes
- Updating several add-ons at once says which ones failed
- The changelog in the About window shows bold text and settings as such, instead of raw `**` marks
- Escape closes the file manager's right-click menu
- Token frames with a backslash in their file name open in the token editor
- Downloads with accented names get a plain-letter name in apps that can't read the accented one
- A system whose books are all missing can be deleted from its edit form
- The file manager no longer offers to move, rename, upload or delete files where the library is read-only, and saving an export no longer starts on a read-only folder
- Two people changing different parts of a character sheet at the same moment both keep their changes
- A GM whose campaign access is turned off can no longer change players' sheets, GMs' notes, hidden map pins or the campaign's rulesets
- A book whose cover file is lost gets it back on the next scan, including books that are a single image
- Books titled from a filename such as `Codex - Orks.pdf` no longer have extra spaces in the middle, including those already in the library

## [1.12.1] - 2026-12-17

### Added

- **Campaign notes save as you write.** Notes shared with others wait for **Save**, with a draft kept in your browser
- Unsaved notes are offered back after a lost connection or a closed tab, and Ctrl+S saves without closing the editor
- **Campaign notes keep their history.** Open **History** on a note to see who changed it, compare a version with the note now, and restore it
- **Deleted notes go to the trash** for 30 days, where whoever deleted them can restore them
- **A book linked onto another system's shelf can stand under a different category there**, without changing its own
- An option to keep a phone or tablet screen awake while a book, character sheet or campaign note is open
- AI assistants connected over MCP can read character sheets, yours and your party's
- Animated tokens: `.webm` and `.mp4` files in the token library play on a loop in their detail view, with a still frame as their thumbnail
- Custom character sheets can give a number field its own −/+ buttons, without using up the sheet's actions
- Content packs can format long text with Markdown, such as a monster's attacks as a list or table

### Changed

- Character sheets can be four times larger: up to 2 MB, 4000 fields, 6000 computed values and 1 MB for each layout
- Pages that AI assistants view are cached like the reader's, and count toward the render queue limit
- The app stays lighter while audio plays, since the playback position no longer redraws the whole page
- The sheet-updates notice marks the sheets installed for everyone

### Fixed

- Accounts linked to a sign-in provider stay tied to it: after a change of provider or of its address, people are linked again by email or username, or an admin keeps or forgets the old links
- Character sheet edits are no longer lost when a save fails, your session runs out or you leave the sheet: they are sent again, or kept in your browser and offered back, and signing out clears them
- Moving to another character while a sheet is still saving no longer mixes up the two characters' edits
- Character sheet formulas give the same value while you edit as after saving, `round` rounds halves up (`round(2.5)` is 3), and `%` of a negative number is never negative
- Pasting or importing a sheet or ruleset with an unquoted date such as `version: 2026-01-01`, or a number that can't be stored such as `Infinity`, no longer fails with a server error
- An admin's **Update** on the Characters page's sheet-updates notice now updates a sheet installed for everyone, instead of installing a personal copy and leaving the notice showing
- Selecting text on a book page now highlights the words themselves instead of boxes beside them
- Searching inside a book now highlights a phrase that runs onto the next line, instead of showing `<mark>` tags around it
- Quick search no longer drops a book whose title matches exactly when many books match
- Sorting the library by book or page count now ranks a collection of systems by the books inside it, instead of treating it as empty
- With folder-name category inference off, setting a book's category no longer moves its file, and moving a book keeps its category
- When a book's move to its new category folder can't be saved, its cover and metadata files now go back with it
- Two system folders whose names differ only in punctuation, such as `Gun&Slinger` and `Gunslinger`, are now separate systems instead of sharing one
- A game system whose shelf holds only books linked from other systems can no longer be deleted as empty, which removed those links
- Deleting a duplicate whose file can't be removed no longer deletes its custom cover and thumbnail
- While a duplicate scan runs, or after one fails, the duplicates list keeps showing the last complete scan instead of mixing in partial results
- Book descriptions newly read from Calibre files or add-ons now show characters such as `&` instead of codes like `&amp;`
- With `RENDER_WORKERS=0`, a damaged PDF's pages, contents and exports now say they could not be read, as they do with render workers, instead of failing with an unexpected error
- A new tag from an edit that then failed, such as a bulk edit refused part-way, no longer stays behind in the tag list
- Creating, uploading or renaming a file or folder with a name or path that is too long, such as a long accented or non-Latin name, now says so instead of failing with a server error
- **Watch for Changes** now picks up changes in the `armory/` folder
- A map, token or 3D model overwritten outside Grimoire now gets its new picture and size on the next rescan
- A 3D-model folder named Armory, Books or Models shows its folder tags on a model's page again, and **Download folder** works for it
- Only one library scan and one backup run at a time, even with several workers and no Valkey, and a change to the rescan or backup schedule always takes effect
- A scan that fails partway through removing systems whose folders are gone no longer leaves a removed system's search text behind
- Weekly rescans and backups set for late evening or early morning now run on the day you picked, in time zones where that time falls on another day in UTC. A weekly schedule set before now shows the day it has really been running on, so check it
- Saving something while signed in to an account that was just deleted now signs you out, instead of failing with a server error
- The sign-in page for AI apps now says that **Read and write** only lets an app add things, not edit or delete them
- Campaign notes with Windows line endings, such as ones imported from an Obsidian vault, now read their code blocks the same as any other note
- The audio player no longer covers the **Save** button in campaign notes
- Tables in GM screen rules, character sheets and campaign notes no longer break short words across lines to fit a long column
- The open section in a GM screen rules panel is highlighted again, instead of showing dark text on a dark button
- Opening something in a system's compendium no longer jumps to the top of the page
- The sidebar's app name no longer wraps onto two lines in a short window, and its subtitle in Dutch, German and Swedish breaks between its two halves instead of mid-word

## [1.12.0] - 2026-12-03

### Added

- **Compendium.** Link content packs to a game system to browse and search its spells, monsters, conditions and rules, from the system's page or the global search
- **Sign in from claude.ai and other hosted AI apps**, with no API key to paste. Turn it on with `MCP_OAUTH_ENABLED=true`
- **Symbolic links in the library are followed**, so you can keep your own folder layout. Grimoire only reads linked folders and never changes them
- **Maps, tokens and audio kept in book folders can show in their galleries.** Turn on **Book-Folder Media in the Galleries** in Settings → Library → Files & folders
- **Character sheets can have buttons and prompts**, such as a long rest, or the choices for a level gained
- Character sheets can also let you reorder lists, show formatted text, and show notes and checkboxes that depend on the item, such as **Attuned**
- Admins can install a character sheet for everyone, and link sheets to a system so players can start a character from its page
- Content packs can define their own content types, such as monsters and conditions
- **Tokens can be edited after they are saved.** Tokens made before this release can't be reopened
- Character tokens show on the campaign page, where you can download, replace or remove them
- Campaign schedules can rotate over two, three or four weeks, with different days each week
- Empty systems can be deleted from their edit form
- Naming patterns can limit a field's length, e.g. `{title:80}`

### Changed

- Large libraries open much faster
- Backups no longer leave gigabytes counted against Grimoire's memory
- A backup now stops if a file fails partway through copying, instead of saving a damaged copy
- Long descriptions in the content browser keep their paragraphs

### Fixed

- Scans no longer skip a system when something else is saving at the same moment
- Scans no longer skip a system that shares its name with the family it is in
- Changing a book's category no longer moves it out of its subfolder
- If a book's file can't be moved when its category changes, Grimoire no longer loses track of the other books changed with it
- Folders with standard names, such as `Maps`, now get the standard category in System Agnostic too. Existing books are updated when you upgrade
- A link that leads back to itself no longer stops a folder from opening or downloading
- Commas in `OCR_LANGUAGES` now work. Use **Re-OCR…** on books read with the old setting
- Scanned books that OCR can't read are no longer retried on every scan. They are marked **OCR failed** after three tries
- Text books saved as UTF-16 are readable and searchable. Use **Re-scan & re-index** on books already in your library
- Retagged audio files show their new title, artist and album. For files retagged before this release, rescan with **Replace all metadata**
- With `RENDER_WORKERS=0`, rendering many pages at once no longer holds up the rest of Grimoire
- Importing a large army roster no longer holds up everyone else
- Large campaign wikis list their notes faster, and long pages with GM secrets save quickly for players
- The campaign storage limit now counts images in notes and tokens
- Campaign files download in Firefox
- You can set a token for your own character in a personal campaign
- A guest's calendar feed stops when guest access is turned off
- Going back to the library, maps or tokens returns you to where you were
- Choosing a contents entry, search result or bookmark in PDF view on a phone goes to that page
- Names that start with a symbol share one `#` tab on the letter rail
- The sidebar scrolls on its own in a short window
- Keyboard focus stays inside character sheet choices, confirmation dialogs and the About window
- Content browser entries with the same name no longer repeat or go missing between pages on PostgreSQL
- English can be chosen when Grimoire picked another language from your browser
- Invisible characters in a book's details no longer break the OPDS feeds
- Over-long or malformed requests get a clear error instead of breaking saved filters or character sheets

## [1.11.1] - 2026-11-19

### Added

- **The library stats split role-playing from wargaming, count variants, and you choose which ones the sidebar shows.** `/api/stats` adds systems, books, pages and book sizes for role-playing and wargame books apart, the size of the maps, tokens, 3D models and audio, and how many variants each collection holds beside its items. Every field it had before is still there, and each total is its two halves added up, so a Homepage widget can show, say, RPG books and wargame books side by side. The sidebar shows up to 10 stats in the order you drag them into: an admin sets everyone's default under **Settings → Sidebar**, and anyone can choose their own under **Settings → Preferences**. **All stats** at the foot of the sidebar, or in the **More** drawer on a phone, opens every stat, with systems, books and pages in a table by game type and a total row, every collection's size, and each collection's items and variants. Settings that hid or showed a stat keep working
- **Character sheet formulas can read one item of a list and work through a list row by row.** `at(list, i)` returns an item by position, counting from 0 or from the end with a negative index, and `at(list, i, 'col')` reads one of its columns or a picked entry's property, as `ref` does. `sum_each`, `max_each`, `min_each` and `count_each` work a formula out once per row, with `row` naming the row and every other name reading the character - so armour class can come from the best equipped armour plus the bonus of every attuned item
- **PDF view works on phones and tablets.** Their browsers can't show a PDF inside a page, so PDF view there now opens Grimoire's own viewer: the whole book scrolls as one column, text can be selected, links work, and you can pinch to zoom. You can highlight, add text and draw on the pages, then save a copy of the PDF with those annotations in it. Phones can now pick PDF view at all - they used to be held to page view
- **An image in a campaign wiki page opens full screen when you click it.** It opens fitted to the screen; click it to see it at its own size and again to fit it back. On a phone you can pinch to zoom and drag to pan. Escape, the close button or a click outside the image closes it

### Changed

- **The content browser's filters narrow each other, and no longer disappear in a large catalog.** Choosing a class narrows the From filter to that class's features, and choosing a spell level narrows the schools to the ones that level has; each filter still lists all its own values, so a choice can always be changed back. A filter used to be hidden once it had more than 50 values, which hid From in any catalog with a few books of subclasses; it now stays up to 500. A character sheet can declare that one filter depends on another (`filter_depends`), and that filter then waits for its parent to be chosen and clears when the parent changes
- **Choosing a game system's cover starts with its own books.** The cover dialog for a system or a collection now opens on the library's book covers, showing only the books in that system and the ones filed under it, so you can pick one without typing its title. Untick "Only … and its sub-folders" to browse the whole library, or switch to Upload for an image of your own
- **Grimoire uses less CPU and memory when nobody is using it.** The server now wakes once a second instead of ten times, the container's health check costs a third of what it did, and the memory a library scan or a busy evening leaves behind is handed back to the system when the scan ends and again after ten minutes without a request (`IDLE_RELEASE`)
- A browser tab left open no longer keeps asking the server for scan progress, duplicate-scan progress and new log lines. It stops when the tab is hidden or after five minutes without input, and catches up the moment you come back. A page with a rescan button on every folder also asks once for all of them, where each button used to ask for itself
- The 3D model viewer redraws only while the model is moving. It used to redraw 60 times a second for as long as the page was open, which kept a CPU core and the GPU busy on a model nobody was touching
- The helper process that reads PDFs during a scan now exits before text recognition starts, not after it. On a library with many scanned books that frees several hundred MB for the hours OCR can take
- A reverse proxy on a Podman network is now trusted without setting anything, like one on a Docker network: `TRUSTED_PROXIES` now defaults to `127.0.0.0/8,::1,172.16.0.0/12,10.88.0.0/16,10.89.0.0/16`, adding the ranges Podman gives its default network and the networks `podman network create` and podman-compose make. If your LAN itself uses those ranges, set `TRUSTED_PROXIES` to just your proxy's address
- A campaign note or note template can hold up to 1,000,000 characters. Saving or importing a longer one is refused with a message giving the limit. Inside a note, a second `[[` now starts a new link, so `[[draft [[The Castle]]` links to The Castle; it used to look for a page called "draft [[The Castle"
- **A book's language is now picked from a list**, so each language appears once instead of as "English", "english" and "en". Existing books are switched over on upgrade, including codes such as `en` or `de-DE` and a language's own name such as "Deutsch". A language that isn't on the list, such as Latin or Thai, is cleared rather than kept, and so is a misspelling such as "Italan"; the upgrade's log names each value it cleared. Metadata you fetch, import or type in still saves even when its language doesn't match, and that language is left unset. A book's language field now holds one language; OCR can still read several from an `.opf` sidecar or the PDF
- **On/off environment variables accept `1`/`yes`/`on` and `0`/`no`/`off` as well as `true` and `false`**, in any case. They used to treat every word but `true` (or, for a few, `false`) as the other answer, so `RATE_LIMIT_ENABLED=1` turned sign-in rate limiting off and `DISABLE_EXTERNAL_ADD_ON_INSTALL=yes` left add-on downloads on. A value that is none of these is now logged as a warning at startup and the setting keeps its default; one that pins an in-app setting, such as `ALLOW_PASSWORD_AUTHENTICATION` or `OIDC_ENABLED`, is left unpinned. If you set one of these variables to anything other than `true` or `false`, check it still means what you intend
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

[Unreleased]: https://github.com/hunter-read/grimoire/compare/v1.12.1...HEAD
[1.12.1]: https://github.com/hunter-read/grimoire/compare/v1.12.0...v1.12.1
[1.12.0]: https://github.com/hunter-read/grimoire/compare/v1.11.1...v1.12.0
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
