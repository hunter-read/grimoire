# Character sheets

Grimoire's character builder is **schema-driven**: a sheet is a JSON document
describing its fields, the values derived from them, and how it is drawn. There
is no game-specific code in Grimoire, so the same engine renders D&D, Draw
Steel, Pathfinder, Cairn or a system you invent this evening.

**Characters** live under Campaigns in the sidebar, each shown as a card with
its art. Sheets and the content your tables play with - **content packs** and
**rulesets** - are both managed from **Manage sheets** there, since the two only
mean anything together.

## Sheets that ship today

The community repository carries ten, each under the licence its game is
published with:

| System | Layout |
| --- | --- |
| Dungeons & Dragons 5e (2024) | Custom |
| Draw Steel | Custom, after the printed sheet |
| Pathfinder 2e | Custom |
| Pathfinder 1e | Custom, after the 2009 sheet |
| Call of Cthulhu 7th Edition | Custom |
| Traveller (Mongoose 2nd Edition) | Custom, after J. Brannen's spreadsheet |
| Cosmere RPG (Mistborn) | Custom |
| Dungeon Crawler Carl | Custom, after the printed sheet |
| Cairn | Default |
| Basic Fantasy RPG | Default |

A *custom* sheet follows its published original's content and order - in
Grimoire's own styling where the publisher's fan policy reserves its look. A *default*
sheet is drawn in plain sections from the same field definitions — perfectly
usable, and all a rules-light game needs.

Each derives the arithmetic its system actually uses: D&D scales proficiency
into saves and passive Perception, Pathfinder adds your level to a check only
once you are trained, Draw Steel works out winded and recovery values from your
stamina, Traveller gives every skill a check DM against each characteristic, and
Basic Fantasy derives the ability bonus table.

## Installing a sheet

**Characters → Manage sheets** is the one place for this. It opens on **Sheets**,
which lists what you have installed and offers two ways to add more, and has a
**Content** tab beside it for the content those sheets draw from - the installed
content packs, then your rulesets. The two are one job, so they sit behind one
button.

- **Browse sheets** lists what the community catalogue offers, with each sheet's
  licence and credit shown before you install anything.
- **Paste a sheet** takes one you wrote or were sent.

Sheets are **per user**, like [themes](themes.md) - installing one changes
nothing for anyone else, so no admin approval is involved. A downloaded sheet is
checked against the catalogue's digest and validated before it is stored; nothing
in a sheet runs. Uninstalling a sheet keeps the characters built on it: they open
showing their stored values until you install it again.

### Updating a sheet

Every character follows your installed copy of its sheet, so updating the sheet
updates all of them. When the catalogue has a newer version of a sheet you
installed from it, Grimoire offers the update in three places:

- A notice at the top of the **Characters** page lists each sheet with your
  version and the new one. **Update all** installs every update in one go.
- **Manage sheets** shows an **Update to v…** button beside the sheet.
- **Browse sheets** shows the same button in place of *Installed*.

A sheet you pasted is never offered an update, even if the catalogue has one
with the same id, because it may be your own edited copy. To switch it to the
catalogue's version, install it from **Browse sheets**.

### Pasting one

Three boxes, because a custom sheet is three things:

| Box | What goes in it |
| --- | --- |
| **Sheet** | The definition: fields, computed values, content types. **JSON or YAML** |
| **Layout** | Optional. A custom layout, as real HTML |
| **Stylesheet** | Optional. Its CSS |

**YAML is usually the better choice** for a sheet you are writing by hand: no
quoting every key, no trailing-comma errors, and you can leave comments. JSON
works too - it is read first, and YAML only if that fails. YAML anchors and
aliases (`&name` / `*name`) are not supported - write the repeated part out.
An unquoted date such as `version: 2026-01-01` is kept as the text you wrote,
and so is every key (`on:` and `1:` are the keys `"on"` and `"1"`). A list or
mapping used as a key, binary data (`!!binary`) and sets (`!!set`) are not
supported.

The layout and stylesheet are separate boxes rather than fields inside the
document because HTML embedded in JSON has to be escaped, which turns a readable
template into one unbroken line of `\"` and `\n`. The community repository keeps
them in sibling files for the same reason. A sheet with no layout is drawn in
plain sections, which is all a rules-light game needs.

Pasting is not a way around the safety rules: a pasted layout goes through the
same tag allowlist as a downloaded one, and a pasted stylesheet through the same
property filter.

### Sheets for everyone (admin)

An admin can install a sheet for **everyone on the server**, so a new player can
start a character straight away and a system's [compendium](compendium.md) has
the sheet to read its content types from. In **Browse sheets**, an admin sees
**Install for everyone** beside each sheet's own **Install**, and **Update
everyone** when the catalogue has a newer version. A pasted sheet goes to
everyone when **Install for everyone on this server** is ticked.

A sheet installed for everyone is listed in every account's **Manage sheets**,
marked *for everyone*. Only an admin can update or remove it, and removing it
keeps every character built on it, as uninstalling your own copy does. For
anyone else the catalogue shows it as **Available to everyone** rather than
offering an install.

Your own copy of the same sheet still wins: someone who installed or pasted
their own keeps using it, so an edit they made survives the admin installing
the stock sheet. Removing your own copy puts you back on the one for everyone.

## Building a character

**New character** opens a dialog: give the character a name, pick the sheet it
is built on, and optionally the campaign it is played in (see
[Campaigns](#campaigns)). Then fill in the sheet. The name you give fills the
sheet's own name field, and renaming either one renames both.
Edits save as you type, so there is no Save button to forget. If your last edit
can't be saved as you leave the sheet - a dropped connection, say - it is kept
in your browser, and the sheet offers it back the next time you open it.

- **Derived values** recalculate live. A modifier updates the instant its score
  changes.
- **Warnings** appear at the top when the sheet notices something - more spells
  prepared than your maximum allows, say. They never block saving: a sheet
  mid-edit is routinely invalid, and losing your work over a state you are on
  your way out of would be worse than the warning.
- **Art** sits in the sheet's header: click the empty thumbnail to add some,
  and the small cross beside it to remove it. The art shows on the character's
  card in the Characters list too, and some sheets draw it large on one of their
  pages - the D&D 5e sheet puts it on Spells & Details.
- **Click the art to see it properly.** It opens large, and on your own
  character this is where you replace it and choose its **framing**: click or
  drag on the picture to pick the part that stays in view, and zoom in on it.
  Every frame keeps that point showing - the square header, the list's card and
  the sheet - so a full-length portrait can show its face rather than its belt.
  A party member sees the art large but cannot change it, unless you have let
  the campaign's GM edit your sheet (see [Letting the GM edit](#letting-the-gm-edit)).
- **Some sheets hold other pictures** - a knight's coat of arms, a ship. Add,
  replace or remove one where the sheet shows it; it saves on upload. Pictures
  follow the art's rules: PNG, JPEG, WebP or GIF, up to 5 MB.
- **Picked entries open.** Click a feat or a spell on the sheet to read the
  whole entry.
- **Sheets can have pages.** The D&D 5e sheet follows the printed one: the
  character on its first page, spellcasting and details on its second.

### Your choices fill in the rest

A sheet can react to what you pick. On the D&D 5e sheet:

- **Picking a class** sets whether you cast spells and with which ability, your
  saving throws, hit dice and maximum hit points - then asks you to choose its
  skill proficiencies.
- **Picking a background** adds its skills and its origin feat. The feat is
  linked to the catalog entry when your content has it, and added by name when
  it does not.
- **Picking a species** sets your speed, size and species traits.

Each skill has one dropdown - not proficient, proficient, or expertise - and
shows its actual bonus beside it; expertise doubles your proficiency bonus.

Species traits, class features and feats all work the same way: each shows its
name with where it came from underneath, and opens to its full description.
Picking a species adds its traits. Anything the installed content lacks - a
homebrew feature, a trait from another book - can be added by hand and given a
description of your own.

Spell slots are worked out from your class and level, and shown as boxes you
tick when you cast. A multiclass caster can set their caster level, or any slot
total, by hand. Spells can be listed whether or not your class casts, since a
feat or a species can grant them, and each spell can note the ability it uses.

Ability scores are entered as a base score plus a background bonus, the way the
2024 rules build them. The sheet warns if the bonuses do not add up - more than
3 in total, or a bonus on an ability your background does not offer - but a
warning never stops you: a table's house rule is as good as the book's.

Change your mind and it follows: swap one background for another and the first
one's skills and feat come off again. Only what a pick added is taken back, so
a skill you gave yourself stays put. A choice it asks for can always be put off
and made by hand later.

### Buttons and questions

A sheet can also carry buttons, and ask you a few questions at once.

- **A button** makes several changes in one press - a long rest that clears
  every counter it recovers and puts hit points back to their maximum. Some ask
  you to confirm first. What a button writes is saved like an edit of your own,
  so anything it changed can be typed over afterwards.
- **A prompt** is a window of questions whose answers the sheet writes down: a
  level gained asks for hit points, then an ability increase or a feat picked
  from the catalog. A pick can open one, and so can a button or a box you tick.
  A sheet can also open one by itself when you open a character - a new
  character's first level, say. That one opens only for the character's own
  player, and put off, it opens again the next time for as long as it applies.
  A short prompt shows everything on one page; a long one can come a page at a
  time, with **Back** and **Next**. Next waits until the page is answered, and
  Back keeps what you answered.

A prompt can always be put off with **Choose later**. One that a pick opened is
then listed above the sheet under **Choices to make**, to open again or
dismiss; one a button opened is simply closed, since the button opens it again.
What a prompt added because of a pick comes off again when you change that
pick, like the pick's own additions.

Some pages can be put off on their own: **Skip, choose later** leaves the rest
of the prompt to finish, and lists that page's question under **Choices to
make**. A level's subclass may have to be chosen now while its feat waits, say.
Going back to a page you skipped asks it again. When one prompt leads straight
to another, **Back** on the second one's first page takes the first back - what
it wrote comes off the sheet - and opens it again with your answers.

A list of catalog entries in a prompt follows your answers as you give them. A
feat that needs another one shows once you tick that one, and goes if you untick
it again.

A field can react to being changed by hand, too - tick Concentrating and the
sheet asks which spell. For a field you type in, it waits until you stop
typing. Changes the sheet makes itself, through a button or a prompt, do not
set these off.

Which buttons and prompts exist is up to the sheet; a sheet without any works
as before.

A sheet can show more than you type in, too. Browsing the catalog, each entry
can carry a note beside its name for what you pick it by - a weapon's mastery,
a spell's school. A list can have columns the sheet fills in for you, such as
what each level gave, shown but not typed into; the rest of the row is still
yours. And longer text, such as notes or a feature's description, can be laid
out with lists, emphasis, tables and links.

What you note against a catalog entry can depend on the entry. An **Attuned**
box can show only on the magic items that need attunement, and stop letting
you tick another once you're at the limit - the ones already ticked can still
be let go. A sheet can also draw a line of its own for each entry you hold,
such as an attack for each magic weapon you have equipped, worked out from the
weapon and your character. An entry you add can start with its notes already
filled in from the entry, such as a wand's charges; you can change them
afterwards like anything else.

Some sheets let you put a list in your own order - your attacks, say, with
your favourite weapon first. Drag a row by the handle beside it, or focus the
handle and use the arrow keys. Something new, such as a weapon you just added,
starts at the top. Renaming a row keeps it where it is, and something the sheet
is not showing for now, such as an attack you only get at a higher level, is
back in its place when it shows again.

### You can set any value

Everything a sheet works out is a suggestion. The table is the authority, not
the formula:

- A value filled in from your choices is marked **auto**. Type over it and it
  is yours; the reset button beside it hands it back.
- A calculated value - Armour Class, a save DC, a modifier - can be clicked and
  set. Everything built on it follows: raise your proficiency by hand and your
  save DC moves with it. An overridden value is underlined, with a reset beside
  it.
- **All values**, in the sheet's header, lists everything the character stores
  and calculates in one plain view, whatever the sheet's own layout shows. A
  sheet written by someone else that leaves a field out, or hides it, can never
  leave that value out of reach.

None of this needs content installed. With no class or species loaded - a
homebrew class you are playing from your own notes, say - every one of these
is simply an ordinary field you fill in.

### What the builder does, and does not do

Grimoire keeps your character's **record** and does its **arithmetic**. It does
not run a game's **character creation procedure** - Traveller's careers,
Cyberpunk's lifepath, a priority table, rolling on random tables. Those differ
completely from game to game, and belong at the table with the book; the sheet
holds what they produced.

Four rules keep it that way, for anyone writing a sheet or asking for a feature:

1. **The record and the arithmetic, never the procedure.**
2. **Everything automatic is a suggestion** - it can be overridden and reset,
   and a warning never blocks saving.
3. **Nothing in the engine is about one game.** A new capability has to be
   general data that two or more games could use as it stands.
4. **Every sheet works with no content installed.**

### Sorting your characters

The Characters page lists the characters you edited most recently first. Once
you have more than one, the **Sort** menu above them offers:

- **Name (A–Z)** or **Name (Z–A)**.
- **System**, which puts each game system's characters under their own heading.
- **Campaign**, which puts each campaign's characters under their own heading,
  in order of campaign name, with characters in no campaign last.
- **Sheet and version**, which groups characters by the sheet they are built
  on, newest version first, and shows the version on each card. That is the
  quick way to see which characters are still on an older version of a sheet.

Characters still being played come first in every order, and retired or dead
ones after them. Sorted by system or campaign, that applies within each group.
The page remembers your choice in this browser.

### Party members

Other players' characters you can read through a campaign (see
[Campaigns](#campaigns)) are kept out of your own list. They appear below it,
under **Party members**, in one group per campaign, ordered by campaign name.
Each card names the player. Within a campaign, the characters follow the sort
you picked. Sorting by system or campaign orders them by name instead, since
they are already grouped by campaign.

Click a campaign's name to fold its group away. Grimoire remembers which
groups you folded in this browser, so a table you only check now and then
stays out of the way.

## The content catalog

A system can ship a **content pack** - spells, classes, feats, kits. Fields that
draw from it open a browser you can search and filter.

A character **references** an entry rather than copying it, so an erratum or an
edit reaches every character that chose it. Anything a pack does not have you
can still type in by hand: every catalog field that allows it has an **Add
custom** button, so the catalog is there when you want it and ignorable when you
do not.

A pack's content can also be read on its own, outside any character: link the
pack to a library system and it fills that system's [Compendium](compendium.md)
tab, where its spells, conditions, monsters and rules can be browsed and
searched. A pack can declare content types its sheet does not have, which is
how the SRD packs carry conditions, rules and monsters. A GM can add entries of
those types to a ruleset too.

## Rulesets

A **ruleset** is a named set of content a table plays with — an SRD, a
supplement, your house rules. It holds exactly the same shape as pack content,
so it appears in the same browser and works with the same formulas. What a
ruleset adds is that you can **edit** it and that it is **scoped**.

Scoping is the useful part. Two games can run the same system and allow
different content:

- A ruleset **belonging to a campaign** is shared with everyone at that table.
  The GM who owns the campaign edits it; the players read it. It is deleted with
  the campaign.
- A ruleset **for the server** is available in every game. Only an admin can
  create one, which is what core rules usually want.
- A **personal** ruleset, labelled *Only you*, is yours alone - nobody else can
  read it, admins included. Importing a character makes one to hold the content
  that came in the file (see [Sharing a character](#sharing-a-character)).

**Characters → Manage sheets → Content** is where you manage them, below the
content packs installed on the server. A content pack is read-only and usable by
every character on its sheet as soon as it is installed; a ruleset is content you
can edit.

### Getting content into one

- **Browse content packs** to get the content itself. This is how the 5.5e SRD
  reaches a table: an admin installs the pack once from the community catalogue,
  and from then on any ruleset can import it in a click. Anyone may browse - a GM
  should be able to see what a pack offers before asking for it - but installing
  is admin-only, because a pack is shared by everyone on the server. Each file is
  checked against the digest the catalogue published before anything is written.
- **Import a content pack** into a ruleset once it is installed. The pack's
  licence and credit are copied onto the ruleset, so SRD content stays attributed
  wherever it is shown.
- **Fork an existing entry.** Pack content is read-only, so changing a spell
  means taking a copy. The copy remembers what it came from.
- **Write one by hand**, filling in the same form the catalog browser reads.
- **Import a document** someone exported, or **Export** yours to send on. The
  paste box reads **JSON or YAML**, like a sheet does. Pick which ruleset it goes
  into and what to do about anything already there: keep it (the default), add
  the incoming copy alongside, or replace it. Defaulting to *keep* means an
  import never silently overwrites your work.

Deleting an entry never damages a character. The sheet shows it as missing, and
the character is intact if the entry comes back.

## Campaigns

Setting a character's campaign puts it on that table, and everyone in the
campaign can read the sheet - which is the point, since a GM should be able to
see what the party is playing. Editing stays with the player who wrote it,
unless they let the GM in (see [Letting the GM edit](#letting-the-gm-edit)).

You can put a character in any campaign you are at the table for:

- **One you run**, whether a GM campaign or a **personal campaign** you keep for
  your own notes as a player.
- **One you have joined.** An invitation you have not accepted yet does not
  count, so it is not offered.

Pick the campaign when you create the character, or change it later from the
dropdown under the character's name in the sheet's header. Choosing **No
campaign** takes the character off the table, and the sheet is private again.
Leaving a campaign, or being removed from it, does the same for every character
you had in it.

### Letting the GM edit

Tick **Let the GM edit** in the sheet's header and the campaign's GM can edit
your character too - fix a typo, take off hit points, add the loot they handed
out. It is off for every new character, and it works the same whatever sheet the
character is built on.

- The GM edits the sheet itself: its values, the character's name, its art and
  the pictures on it. Where the character is played, its status, and this
  setting stay yours, and only you can delete the character.
- Only the GM who runs the campaign gets in. The other players at the table
  still just read the sheet.
- Moving the character to another campaign, or leaving the campaign, turns it
  off, so a new GM has to be let in again.
- It is only offered when the campaign has a GM besides you - not for a
  character in no campaign or in your own personal campaign.

### Giving a character to a player

A GM can prepare characters for their players: pregens for a one-shot, a
replacement mid-campaign, or a sheet set up for someone new to the builder.
Create the character in a campaign you run, then pick a player from **Give to
player…** in the sheet's header. The menu lists the players who have joined
that campaign, guests included. It does not appear for a character in no
campaign, or in a campaign someone else runs.

The character becomes the player's, as if they had made it:

- It stays in the campaign, with its portrait and pictures.
- **Let the GM edit** is switched on, so you can keep adjusting it. The player
  can switch that off like any other time.
- If the player later leaves the campaign or is removed from it, the character
  goes with them like any other they play there: out of the campaign, and no
  longer editable by you.
- If the player hasn't installed the sheet, your copy is installed for them.
  If they already have it, their copy is used, even an older one, so check
  for a sheet update if the character was built on a newer version.
- Content you picked from your own *Only you* rulesets is copied into a new
  personal ruleset for the player, named after the character, so the
  character still reads correctly for them. Content from packs, server
  rulesets and the campaign's own rulesets is left as it is, since the player
  can already read it.

There's no undo. To get a character back, ask the player to export it for you.

### More than one character in a campaign

Characters die, retire and get replaced, so a player can have any number of
characters in the same campaign. Rather than deleting the old one to make room,
set its **status** - the second dropdown in the sheet's header - to **Retired**
or **Dead**. It stays readable, with its art greyed out on the Characters page,
listed after the characters still being played.

## Sharing a character

**Export character** from the sheet's header writes a self-contained file:
every referenced entry is embedded, and the sheet definition travels with it.
That means it opens on a server that has neither the pack nor the ruleset it
was built from.

Importing prefers what the receiving server already has and falls back to what
is in the file, so a shared character picks up local corrections rather than
freezing what the sender happened to have. The character's status comes with
it, and so do its art (with its framing) and any other pictures on the sheet;
its campaign does not, since that belongs to the server it came from.

Anything the file carries that your server lacks - a homebrew spell, say - is
added to a new **personal** ruleset named after the import, so the sheet reads
correctly without sharing that content with anyone else. Put the character in a
campaign and the party still sees it whole: a sheet always reads its entries the
way its owner does.

## Printing a sheet

The printer button in the sheet's header shows the sheet as it will look on
paper. Anyone who can open the character has it, so a GM can print a player's
sheet; like the sheet itself, it needs the character's sheet installed for you.
**Print or save as PDF** opens your browser's print dialog; to keep a PDF, choose
*Save as PDF* there as the printer.

- **Orientation** is portrait or landscape, and **Paper** is A4, A5, Letter or
  Legal.
- **Size** starts at **Fit to page**, which picks the size that uses the fewest
  pages while staying readable. **Small**, **Medium** and **Large** set it
  yourself.
- **Add full descriptions** puts the text of the character's spells, features
  and other picks after the sheet. It appears when there is something to add.

Every page of the sheet is printed in order, each starting on new paper, with
the character's name and the page number in the margin where the browser supports
it. Buttons and menus are left out. An empty field becomes a blank to write on,
and an empty list a few blank rows, so a new character prints as an empty form.
What the sheet is hiding, such as a spell list for a class that casts none, stays
out of the print too.

Your choices are remembered in the browser you made them in.

Chrome and Edge fill the pages best. Firefox moves a row of boxes to the next
page rather than splitting it, which can leave part of a page empty; try another
size if it does. If your browser prints the page's address on the sheet, turn off
headers and footers in its print dialog.

## Importing from other tools

**Characters → Import a character** also reads characters built elsewhere -
a Forge Steel hero, a Pathbuilder 2e export - through **character importers**:
community [add-ons](addons.md). Grimoire has no built-in knowledge of any other tool's
format. There are far too many character builders for that, and each one
changes its format on its own schedule, so a fix ships as an add-on update
rather than a Grimoire release.

### Getting an importer

The dialog lists the importers you can use and, under **More importers**, the
ones the catalogue offers that you do not have:

- **Install** - an importer that only reads files you upload, with no code of
  its own, can be installed by anyone for their own account, the same way you
  install a sheet. Forge Steel and Pathbuilder are both this kind. Nobody else's
  list changes, and you can remove it again from the same list.
- **Ask an admin to install this** - an importer that fetches characters from
  a link has the server contact another site, and one with a script runs code
  on the server, so those are an admin's call. An admin sees **Install for
  everyone** in the dialog instead, or a link to **Settings → Add-ons** when
  the importer has a script, where it asks for consent. D&D Beyond and
  DiceCloud are both this kind.

An importer an admin installs is available to everyone, and replaces a copy
you installed yourself.

### Importing

Drop a file on the dialog, or choose one. Grimoire works out which importer it
belongs to from the file's extension and contents, so there is nothing to pick.
A Grimoire export still imports as described [above](#sharing-a-character). An
importer that reads links adds a paste box. **Read it as** is only needed when
two importers both recognise a file. The dialog lists the importers installed
on your server, with the sheet each one builds on.

What an import does:

- **It builds the character on the importer's sheet.** If you do not have that
  sheet yet, it is installed from the catalogue for you.
- **Picks become references.** A class, a spell or a feat is matched by name
  against the installed content packs and the rulesets you can read, exactly
  as if you had picked it from the catalogue. Something your content lacks - an
  ancestry from a book you have no pack for - is kept as a custom entry,
  carrying the description from the export where there is one, so nothing you
  chose is lost.
- **Derived values are left to the sheet.** Stamina, hit points, AC and speed
  follow from your class, kit and ancestry here as they do for a character you
  build by hand, so the importer does not freeze them at the values in the file.
- **It is a one-time copy, not a sync.** Editing the character in Grimoire never
  reaches back to the tool it came from, and re-importing makes a new character.

A portrait embedded in the export (Forge Steel keeps one) comes along too.

Some sources need something from you - an API key for a private character, say.
An importer that does shows the field once it is chosen, and if an import turns
out to need it, the dialog selects that importer, marks the field, and offers
**Try again** with the same file or link. What you type is sent with that one
import and never stored.

| Importer | Reads | Builds on |
| --- | --- | --- |
| Forge Steel | `.ds-hero` files from Forge Steel's **Export** | Draw Steel |
| Pathbuilder 2e | The JSON from **Menu → Export → Export JSON** - open its link in your browser and save the page | Pathfinder 2e |
| D&D Beyond | A character's link - its **Character Privacy** setting must be **Public** | D&D 5e (2024) |
| DiceCloud v1 | A character's link. A private one asks for your DiceCloud API key, used for that one import | D&D 5e (2024) |

Pathbuilder's site blocks requests that do not come from a browser, so
Grimoire cannot fetch an Export JSON link itself. Open the link, save the page
as a `.json` file, and upload that.

To support another tool, write an importer - see
[Writing a character importer](https://github.com/grimoire-codex/community-add-ons/blob/main/docs/character-importers.md)
in the community repository. Most are a page of YAML mapping the tool's export
onto a sheet's fields; a format YAML cannot express can ship a script instead.

## Writing your own sheet or content pack

A sheet you write works exactly like a catalogue one: paste it under **Manage
sheets → Paste a sheet** and it is installed for you. To share it, contribute it
to the [community repository](https://github.com/grimoire-codex/community-add-ons):

- [Adding a character sheet](https://github.com/grimoire-codex/community-add-ons/blob/main/character-sheets/README.md) -
  a walkthrough, from the first field to the pull request.
- [Character sheet reference](https://github.com/grimoire-codex/community-add-ons/blob/main/docs/character-sheets.md) -
  every field type, formula function, layout directive, HTML tag and CSS
  property a sheet can use.
- [Adding a content pack](https://github.com/grimoire-codex/community-add-ons/blob/main/content-packs/README.md) -
  the spells, classes and feats a sheet draws from, and the licensing they need.

Content for one table rather than everyone is better as a
[ruleset](#rulesets), which needs no pull request.

### How your sheet prints

Any sheet [prints](#printing-a-sheet) without extra work: it keeps its own
layout and styles, and is scaled to the paper. To adjust it, put rules in the
sheet's stylesheet:

```css
@media print {
  .portrait-panel { display: none; }
  .spellbook { break-before: page; }
  .attack-card { break-inside: avoid; }
}
```

- **Page breaks** are set with `break-before`, `break-after`, `break-inside`,
  `orphans` and `widows`. Each `<g-tab>` already starts a new page, and small
  boxes and list rows are already kept whole.
- **Width conditions** such as `@media (max-width: 700px)` compare against the
  width the sheet is laid out at before it is scaled, not the paper's.
- **`@media (orientation: landscape)`** follows the orientation the reader
  picked.
- **`@media screen`** rules do not apply on paper.
- **A `<g-repeat>`** prints a block for each row there is, so it prints nothing
  for an empty list. Use a list field where players should get blank rows.
- **`mobile_layout_html` is never used**: a print always has the desktop layout.
- **Rules for `input`, `select` and `textarea`** also style the text that
  replaces those controls on paper.

## Pointing at a different catalogue (admin)

The sheet catalogue follows whichever add-on index is configured under
**Settings → Add-ons**, so setting that to a branch's `index.json` points
themes, note templates and sheets at that branch together. The dialog shows
which catalogue the listing came from, so it is obvious when you are not on
`main`.

That setting takes a **comma-separated list**, so you can offer several
catalogues at once — the official one alongside a friend's fork, say. Sheets
from every source appear together, labelled with the host they came from when
more than one is configured, and installing one picks that source's copy even
if another offers a sheet by the same name. A source that cannot be reached is
called out rather than quietly leaving its sheets out of the list.

A source can be a **private repository**, for licensed or non-SRD sheets and
content packs that should stay within one table. Give it an access token under
**Settings → Add-ons** and its sheets and packs install and update like any
other - see [Private sources](addons.md#private-sources).

## Installing content packs (admin)

Packs are server-wide, so installing one needs an admin. The usual way is
**Characters → Manage sheets → Content → Browse content packs**, which lists
what the community catalogue offers. An installed pack there can be
**reinstalled**, **updated** when the catalogue has a newer version, or
**uninstalled**. Uninstalling also sits beside each pack under **Settings →
Add-ons → Content packs**.

A pack can also be installed by hand: put its directory in `character-content/`
inside your data directory, then **Reload from disk** on that settings page.
Deleting the directory by hand works too - a pack whose directory is gone stops
being listed as installed.

Uninstalling leaves characters intact: an entry they reference shows as not
installed until the pack comes back. A ruleset that imported the pack keeps its
own copy of the entries, so it is unaffected; to pick up a newer version of the
pack in a ruleset, import it again and choose **Replace it**.

Each pack lists its licence and the credit it must be shown under, rendered
exactly as the licence requires.
