/**
 * Finding the entries a compendium entry names, in its own text.
 *
 * The server works out which entries are linked and which fields name them (see
 * `docs/compendium.md`); this only finds those names where they are read, so
 * each can open its entry. A name is matched whole, never inside a sentence: a
 * cleric's "Light armor" is not the Light spell.
 */
import type { Schema } from '../../api'

type Group = Schema<'CompendiumRelatedGroup'>
export type LinkedEntry = Schema<'CompendiumRelatedEntry'>
/** A stretch of text, with the entry it names if it names one. */
export interface TextPart {
  text: string
  entry?: LinkedEntry
}

const fold = (text: string) => text.trim().replace(/\s+/g, ' ').toLowerCase()

// Between the names in a list, around a "(3rd)" or a "(Berserker)", and the full
// stop that ends it.
const SEPARATOR = /([,;\n()]|\.(?=\s*$))/
// A name can hold a separator itself: "Weapon Mastery (Fighter)" is two pieces
// and what divides them, and more.
const MAX_PIECES = 7
// "Features: ..." at the start of a line.
const LABELLED_LINE = /^(\s*([^:\n]{1,40}):[^\S\n]+)(.*)$/

/** Each name with the one entry it means; a name two entries share means neither. */
function entriesByName(groups: Group[]): Map<string, LinkedEntry> {
  const shared = new Map<string, LinkedEntry[]>()
  for (const entry of groups.flatMap((group) => group.entries || [])) {
    const name = fold(entry.name)
    if (name) shared.set(name, [...(shared.get(name) || []), entry])
  }
  const found = new Map<string, LinkedEntry>()
  for (const [name, entries] of shared) {
    // A ruleset's house version is listed beside the pack's own entry, which is
    // the one the name was written for.
    const fromPacks = entries.filter((entry) => !entry.ruleset)
    const meant = fromPacks.length ? fromPacks : entries
    if (meant.length === 1) found.set(name, meant[0])
  }
  return found
}

function splitNames(text: string, names: Map<string, LinkedEntry>): TextPart[] {
  if (!names.size) return [{ text }]
  // Odd pieces are the separators.
  const pieces = text.split(SEPARATOR)
  const parts: TextPart[] = []
  let plain = ''
  for (let start = 0; start < pieces.length;) {
    let taken = 0
    if (start % 2 === 0) {
      // The longest first, so a name with a bracket wins over the part before it.
      const longest = Math.min(MAX_PIECES, pieces.length - start)
      for (let length = longest - ((longest + 1) % 2); length > 0; length -= 2) {
        const whole = pieces.slice(start, start + length).join('')
        const entry = names.get(fold(whole))
        if (!entry) continue
        const name = whole.trim()
        const at = whole.indexOf(name)
        plain += whole.slice(0, at)
        if (plain) parts.push({ text: plain })
        parts.push({ text: name, entry })
        plain = whole.slice(at + name.length)
        taken = length
        break
      }
    }
    if (!taken) {
      plain += pieces[start]
      taken = 1
    }
    start += taken
  }
  if (plain) parts.push({ text: plain })
  return parts
}

/** A field that names entries of `types`: the first type with the name is meant. */
export function linkField(text: string, groups: Group[], types: string[]): TextPart[] {
  const names = new Map<string, LinkedEntry>()
  for (const type of types) {
    const ofType = entriesByName(groups.filter((group) => group.content_type === type))
    for (const [name, entry] of ofType) if (!names.has(name)) names.set(name, entry)
  }
  return splitNames(text, names)
}

/** Prose: only a line that says what it lists, such as "Features: Rage (1st)". */
export function linkProse(text: string, groups: Group[]): TextPart[] {
  const parts: TextPart[] = []
  text.split(/(\r?\n)/).forEach((line) => {
    const [, lead, label, rest] = LABELLED_LINE.exec(line) || []
    const listed = label
      ? groups.filter((group) =>
          [group.label, group.label_plural].some((own) => own && fold(own) === fold(label))
        )
      : []
    if (listed.length) parts.push({ text: lead }, ...splitNames(rest, entriesByName(listed)))
    else parts.push({ text: line })
  })
  return parts
}
