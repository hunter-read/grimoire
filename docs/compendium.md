# The compendium

A game system's **Compendium** tab collects the rules content linked to it -
spells, conditions, monsters, classes, rules - in one place you can browse and
search. It reads [content packs](characters.md#the-content-catalog), so a fresh
server with the D&D 5e SRD pack installed has a working compendium as soon as
the pack is linked to a system. Nothing needs to be imported.

- [Setting one up](#setting-one-up)
- [Reading it](#reading-it)
- [Character sheets for a system](#character-sheets-for-a-system)
- [Where the content comes from](#where-the-content-comes-from)
- [Who sees what](#who-sees-what)
- [Writing a pack for it](#writing-a-pack-for-it)

## Setting one up

A system's compendium is made of the packs and sheets **linked** to it. A GM or
an admin sets them from the system's page:

1. Open the system and choose **Edit**.
2. Under **Compendium**, tick the **content packs** that should fill it, and the
   **character sheets** its players use.

Each tick is saved at once, like a cover upload. A system can link more than one
pack - the SRD and a homebrew pack, say - and one pack can be linked to more
than one system, so the SRD can serve both a "D&D 5e" and a "D&D 5e (2024)"
shelf.

The packs are the ones installed on the server (see
[Installing content packs](characters.md#installing-content-packs-admin)). The
sheets are your own and the ones an admin installed for everyone (see
[Sheets for everyone](characters.md#sheets-for-everyone-admin)).

A link is kept by the pack's or sheet's id, not by the installed copy, so
uninstalling the SRD and installing it again - or updating it - leaves the
system linked. A link whose pack is not installed right now is shown as **not
installed** in the edit form, where it can be unticked.

Once anything is linked, the system's page has two tabs: **Books** and
**Compendium**.

## Reading it

The Compendium tab lists each kind of content the linked packs hold, with how
many entries it has. Open one to get a list you can:

- **search** - by name and the fields its pack marks as searchable,
- **filter** - by the fields its pack marks as filters, such as a spell's level
  and school or a monster's type and challenge rating. A filter that depends on
  another, such as a subclass on its class, waits until its parent is chosen,
- **page** through, 50 at a time.

Each entry opens on its own address, so you can bookmark it or paste a link to
it in a campaign note. What you searched and filtered is kept while you move
between an entry and its list.

The search box above the list looks across every kind at once.

Entries also turn up in the global **Search**, in a **Compendium** section
beside the books. The **System** filter there narrows them too, and an entry
opens in the system you picked.

### Linked entries

An entry's page lists the entries it is linked to, grouped by kind, each opening
its own page. A class shows its subclasses, features and spells; a subclass or a
feature shows its class; a race shows its traits. A link reads both ways, so
whichever end names the other, both pages show it.

The names in the entry itself are links too: click the class on a subclass, or a
feature in its list of features, to open that entry. In a description this is
done for a line that starts with the kind of entry it lists, such as
`Features: Arcane Armor (3rd), Extra Attack (5th)`. A name that could mean two
entries is left as text.

Nothing has to be set up for this. Grimoire reads the links out of what the
entries already say - see [Writing a pack for it](#writing-a-pack-for-it) for
which fields count - so every installed pack has them, and so does a ruleset's
house version. Fields that only hold other entries' ids are left off the page,
since they are for linking rather than reading. Entries link across the packs a
system has: a subclass from a supplement appears on the SRD's class, as long as
both packs are for the same sheet.

### Credits

Each entry's page ends with the credit of the pack or ruleset it comes from, word
for word, as open game licences such as ORC and CC BY 4.0 require. An entry in a
ruleset that may be a copy of a pack's keeps that pack's credit too. The other
pages list the linked packs, each with its licence, and when several packs are
linked each entry in a list says which one it is from.

## Character sheets for a system

The sheets linked to a system are listed on its page as shortcuts. Choosing one
opens **Characters** with a new character already set to that sheet. A sheet you
don't have - it is neither yours nor installed for everyone - is named but not a
link, so you know which one to install.

## Where the content comes from

- **Linked content packs.** Their entries, read-only.
- **Rulesets** written for the same sheets: the server's, your campaigns', and
  your own personal ones. A table's house version of a spell appears beside the
  pack's, marked with the ruleset it comes from. A ruleset that is an unchanged
  copy of a linked pack - one the SRD was imported into - is not shown twice.

How an entry reads comes from the add-ons themselves, never from Grimoire:

1. the sheet the pack is for, if you have it (your own copy, or one installed
   for everyone),
2. otherwise the content types the pack declares itself - this is how a pack
   carries reference material such as conditions or monsters that no sheet uses,
3. otherwise the entry's own values, each shown under its key.

A system with sheets linked but no pack still has a compendium if a ruleset is
written for one of those sheets.

## Who sees what

The compendium follows the system. Anyone who can open the system can read its
compendium; a system hidden from you hides its compendium too, and its entries
stay out of your search. A ruleset's entries reach only the people who can read
that ruleset - a GM's personal ruleset stays the GM's. Guest accounts have no
library access, so they have no compendium either.

Changing what a system is linked to is for GMs and admins, like the rest of its
edit form.

## Writing a pack for it

A content pack is a directory of JSON files, one per content type. The
community repository's
[content pack guide](https://github.com/grimoire-codex/community-add-ons/blob/main/content-packs/README.md)
covers the format. For the compendium, two parts matter:

- A pack's `_meta.json` may declare **content types of its own**, under
  `content_types`, in the same shape a character sheet uses. That is how the SRD
  packs carry conditions, rules and monsters. If the pack's sheet declares a type
  of the same name, the sheet's declaration is used.
- A type's `search_fields`, `filter_fields`, `filter_depends`, `sort_default` and
  `compact_display` decide how its list searches, filters, sorts and reads. A
  field of type `textarea` keeps its paragraphs.
- [Links between entries](#linked-entries) come from the names of the fields:
  - `<type>_id` or `<type>_ids`, such as `feature_ids`, holds the ids of that type's
    entries, separated by commas. This is the surest way to link.
  - A field named after a type, such as `class`, `classes`, `feature_names` or
    `signature_spells`, holds the names of that type's entries. It is not read
    when there are ids for the same type.
  - `origin`, `traits`, `prerequisite` and `prerequisites` may name a class, a
    subclass, an ancestry or anything else entries belong to. An `origin` may be
    written `Fury (Berserker)` to name both the class and the subclass, and a
    prerequisite may also name a feature or a feat.

  A name has to be an entry's whole name; upper and lower case do not matter. When
  two entries of one pack share it, no link is made, so give ids there.
- A `textarea` with `"format": "markdown"` is drawn as Markdown: lists, tables,
  headings, **bold** and links. As in any Markdown, a single line break is read as
  a space, so leave a blank line between paragraphs. Search reads the words, not the link addresses. A
  link can open a book at a page, as in `[Rules, p. 87](/library/book/<id>?page=89)`,
  but book ids differ between servers, so such a pack suits one library.

```json
"attacks": { "type": "textarea", "label": "Attacks", "format": "markdown" }
```

Grimoire refuses a pack whose declared types do not validate, with a message
naming the problem, so a typo shows up when the pack loads rather than as an
empty compendium.
