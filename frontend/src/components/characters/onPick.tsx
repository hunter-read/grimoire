// What picking an entry does to the rest of a character.
//
// A content_ref field may carry `on_pick` rules: picking a background grants
// its skills and origin feat, picking a class asks for its skill choices. The
// rules are data in the sheet, so this engine knows nothing about any game.
//
// Everything a pick adds is recorded under `_granted[field]`, which is what
// lets re-picking take it back off: switch Acolyte for Sage and the Acolyte's
// skills go, rather than the sheet accumulating every background ever tried.
// Only what a pick actually *added* is recorded, so a skill the player already
// had is never removed by changing their mind about something else.
//
// The result is ordinary data. Nothing here locks a value: the player can
// remove a granted feat or add a skill no pick offered, and a sheet with no
// content installed at all works exactly as it did before.

import type { Schema } from '../../api'
import { startEntryRow } from './entryRows'
import type { EntryListDefinition, SheetValues } from './entryRows'

export const GRANTED_KEY = '_granted'

type Values = Record<string, unknown>

// What one pick added, per target field: `{skills: ['arcana']}`.
type Grants = Record<string, string[]>

/** One `on_pick` rule on a content_ref field. */
interface PickRule {
  grant?: string
  choose?: string
  prompt?: string
  ref?: string
  name?: string
  from?: string
  names?: string
  carry?: Record<string, string>
  count?: number | string
  label?: string
}

interface PickField {
  type?: string
  options?: unknown[]
  on_pick?: unknown
  content_type?: string
  default?: unknown
  default_from?: unknown
}

/** The parts of a schema document a pick reads. */
interface PickDocument {
  fields?: Record<string, PickField | undefined> | null
}

/** A choice a pick still asks the player to make: "choose 2 skills". */
// A type alias rather than an interface, so it fits a `Record<string, unknown>`.
export type PickChoice = {
  source: string
  target: string
  count: number
  options: string[]
  label: string
}

/** How the catalog resolves entry ids, keyed by id: with the entry itself, when it sends it. */
export type ResolvedRefs = Record<
  string,
  Pick<Schema<'ResolvedEntry'>, 'content_type' | 'source' | 'missing'> &
    Partial<Pick<Schema<'ResolvedEntry'>, 'data' | 'name'>>
>

interface PlanPickArgs {
  document?: PickDocument | null
  data?: Values | null
  field: string
  entry?: Values | null
  lookup?: (ids: string[]) => Promise<ResolvedRefs | null | undefined>
  // The sheet, for the per-entry `default_from` of an entry granted into a
  // content list; worked out only when one needs it.
  sheet?: SheetValues
}

// A property read off an entry as a list: a real list, kept item for item, or
// comma-separated text for content written before lists were declared - so a
// value holding a comma needs a list. An object (a content_list's row, an
// `entry` step's answer) is read by `key`: its `_ref` for an id, its `name`
// for a name; one object on its own is a list of one. A number is not: a
// formula reads a missing property as 0, which would grant an entry "0".
//
// `slots` keeps the empty items of comma-separated text, for a list paired
// with another by position (`from` with `names`): dropping one there would
// shift every name after it onto the wrong id.
export function asList(
  value: unknown,
  key: '_ref' | 'name' = '_ref',
  { slots = false }: { slots?: boolean } = {}
): string[] {
  const read = (item: unknown): string => {
    if (item && typeof item === 'object') {
      const own = (item as Values)[key]
      return own === undefined || own === null ? '' : String(own)
    }
    return item === undefined || item === null ? '' : String(item)
  }
  if (Array.isArray(value)) return value.map(read)
  if (typeof value === 'string') {
    const items = value.split(',').map((item) => item.trim())
    return slots ? (items.some(Boolean) ? items : []) : items.filter(Boolean)
  }
  if (value && typeof value === 'object') {
    const one = read(value)
    return one ? [one] : []
  }
  return []
}

function optionValues(definition: PickField | undefined): string[] {
  return (definition?.options || []).map((option) =>
    option && typeof option === 'object'
      ? String((option as { value?: unknown }).value)
      : String(option)
  )
}

// The one comparison every key a list row is matched by goes through:
// trimmed, and in any case.
export function sameKey(a: unknown, b: unknown): boolean {
  const norm = (value: unknown) =>
    String(value ?? '')
      .trim()
      .toLowerCase()
  return norm(a) === norm(b)
}

// The key a content-list row is recorded under: a reference's id, a freeform
// entry's name; null for anything else.
export function rowKey(value: unknown): string | null {
  if (!value || typeof value !== 'object') return null
  const item = value as Values
  if (item._ref !== undefined && item._ref !== null) return String(item._ref)
  return item._inline ? String(item.name ?? '') : null
}

// Whether a content-list item is the one a grant recorded under `key`. Exact:
// a record holds the key of the very row it added, so taking it back never
// reaches a row the player added by hand that differs only in case - a
// reference `lucky` beside a granted freeform "Lucky". Only `unpick`, which
// matches a player's answer against the rows, goes through `sameKey`.
function matchesKey(value: unknown, key: string): boolean {
  const own = rowKey(value)
  return own !== null && own === key
}

function currentList(data: Values | null | undefined, patch: Values, target: string): unknown[] {
  const value = target in patch ? patch[target] : data?.[target]
  return Array.isArray(value) ? [...value] : []
}

/**
 * Add granted values to a multiselect or granted entries to a content list,
 * skipping any it already holds; `record` hears each one added. Shared by a
 * pick's `grant` rules and a prompt's `grant` step.
 *
 * `pairs` are `[id, name]`: a multiselect takes the ids among its options; a
 * content list takes a reference when the catalog really has the id as its
 * content type, otherwise a freeform entry named `name` (or the id) with the
 * `carried` values. Returns the new list, or null for any other field.
 *
 * A row added to a content list starts its per-entry fields as one added by
 * hand does, its `default_from` read against `sheet` (or nothing but the row,
 * without one).
 */
export function grantInto({
  definition,
  list,
  pairs,
  carried = {},
  resolved = {},
  record,
  sheet,
}: {
  definition: PickField
  list: unknown[]
  pairs: [string, string][]
  carried?: Values
  resolved?: ResolvedRefs
  record: (key: string) => void
  sheet?: SheetValues
}): unknown[] | null {
  if (definition.type === 'multiselect') {
    // A multiselect with no options takes any value, as a prompt's `add` does.
    const allowed = new Set(optionValues(definition))
    for (const [value] of pairs) {
      if (!value || (allowed.size && !allowed.has(value)) || list.includes(value)) continue
      list.push(value)
      record(value)
    }
    return list
  }
  if (definition.type !== 'content_list') return null
  const start = (item: Values, entry: Values | null): Values =>
    startEntryRow(definition as EntryListDefinition, item, entry, sheet ?? {})
  for (const [id, name] of pairs) {
    const found = id ? resolved[id] : null
    // A reference only when the catalog really has this id *as this type* -
    // resolve does not filter by type, and a feat and a spell may share an
    // id. Otherwise the name, so the player still sees what they were given
    // even without the content installed.
    if (found && !found.missing && found.content_type === definition.content_type) {
      if (!list.some((item) => matchesKey(item, id))) {
        const item = found.source ? { _ref: id, _source: found.source } : { _ref: id }
        const entry = found.data ? { ...found.data, name: found.name } : null
        list.push(start(item, entry))
        record(id)
      }
    } else if (name || id) {
      const label = name || id
      if (!list.some((item) => matchesKey(item, label))) {
        list.push(start({ _inline: true, ...carried, name: label }, null))
        record(label)
      }
    }
  }
  return list
}

/**
 * Work out what picking `entry` into `field` changes.
 *
 * @param {object} args
 * @param {object} args.document  the validated schema
 * @param {object} args.data      the character's data, *before* this pick
 * @param {string} args.field     the content_ref field that was picked
 * @param {object|null} args.entry  the picked entry's own properties, or null
 *   when the pick was cleared
 * @param {(ids: string[]) => Promise<object>} [args.lookup]  resolves entry ids
 *   to `{content_type, source, missing}`, for granting a reference only when
 *   the catalog really has it
 * @returns {Promise<{patch: object, choices: object[]}>} the data to write, and
 *   any choices the player still has to make
 */
export async function planPick({
  document,
  data,
  field,
  entry,
  lookup,
  sheet,
}: PlanPickArgs): Promise<{ patch: Values; choices: PickChoice[]; prompts: string[] }> {
  const fields = document?.fields || {}
  const rules: PickRule[] = Array.isArray(fields[field]?.on_pick)
    ? (fields[field]!.on_pick as PickRule[])
    : []
  const patch: Values = {}
  const choices: PickChoice[] = []
  // The sheet's prompts this pick opens, reading the picked entry as `row`.
  const prompts: string[] = []

  const granted: Record<string, Grants> = {
    ...((data?.[GRANTED_KEY] || {}) as Record<string, Grants>),
  }
  const previous: Grants = granted[field] || {}
  const hadGrants = Object.keys(previous).length > 0
  delete granted[field]

  // Take back whatever the previous pick added.
  for (const [target, keys] of Object.entries(previous)) {
    const remove = new Set((keys || []).map(String))
    const list = currentList(data, patch, target)
    const targetType = fields[target]?.type
    patch[target] =
      targetType === 'content_list'
        ? list.filter((item) => ![...remove].some((key) => matchesKey(item, key)))
        : list.filter((value) => !remove.has(String(value)))
  }

  const recorded: Grants = {}
  const record = (target: string, key: string) => {
    recorded[target] = [...(recorded[target] || []), key]
  }

  if (entry && rules.length) {
    // Resolved up front, in one request, for every reference any rule grants.
    const wanted: string[] = []
    for (const rule of rules) {
      if (!rule.grant) continue
      if (rule.ref && entry[rule.ref]) wanted.push(String(entry[rule.ref]))
      if (rule.from && fields[rule.grant]?.type === 'content_list') {
        wanted.push(...asList(entry[rule.from]).filter(Boolean))
      }
    }
    let resolved: ResolvedRefs = {}
    if (wanted.length && lookup) {
      try {
        resolved = (await lookup(wanted)) || {}
      } catch {
        // No catalog to ask is the same as the catalog not having it: the
        // grant falls back to a named entry rather than failing the pick.
        resolved = {}
      }
    }

    for (const rule of rules) {
      if (rule.prompt) {
        prompts.push(rule.prompt)
        continue
      }
      if (rule.grant) {
        const target = rule.grant
        const definition = fields[target]
        if (!definition) continue

        const carried: Values = {}
        for (const [toKey, fromKey] of Object.entries(rule.carry || {})) {
          if (entry[fromKey] !== undefined) carried[toKey] = entry[fromKey]
        }
        // One entry (`ref`/`name`) or several (`from`, with `names` in the
        // same order to fall back to).
        const names = rule.names ? asList(entry[rule.names], 'name', { slots: true }) : []
        const pairs: [string, string][] =
          rule.from || definition.type === 'multiselect'
            ? asList(entry[rule.from!], '_ref', { slots: !!rule.names }).map((id, i) => [
                id,
                names[i] || '',
              ])
            : [
                [
                  rule.ref ? String(entry[rule.ref] ?? '') : '',
                  rule.name ? String(entry[rule.name] ?? '') : '',
                ],
              ]
        const list = grantInto({
          definition,
          list: currentList(data, patch, target),
          pairs,
          carried,
          resolved,
          record: (key) => record(target, key),
          sheet,
        })
        if (list) patch[target] = list
        continue
      }

      if (rule.choose) {
        const target = rule.choose
        const definition = fields[target]
        if (!definition) continue
        const allowed = new Set(optionValues(definition))
        const options = asList(entry[rule.from!]).filter((value) => allowed.has(value))
        const count =
          typeof rule.count === 'string' ? Number(entry[rule.count]) || 0 : Number(rule.count ?? 1)
        if (count > 0 && options.length) {
          choices.push({ source: field, target, count, options, label: rule.label || '' })
        }
      }
    }
  }

  if (Object.keys(recorded).length) granted[field] = recorded
  if (hadGrants || Object.keys(recorded).length) patch[GRANTED_KEY] = granted
  return { patch, choices, prompts }
}

/**
 * Apply the values a player chose in a `choose` prompt.
 *
 * Recorded under the same source as the pick that asked, so re-picking the
 * class later takes the chosen skills back off along with everything else.
 */
export function applyChoice({
  data,
  choice,
  picked,
}: {
  data?: Values | null
  choice: Pick<PickChoice, 'source' | 'target'>
  picked?: unknown[] | null
}): Values {
  const list: unknown[] = Array.isArray(data?.[choice.target])
    ? [...(data![choice.target] as unknown[])]
    : []
  const added: unknown[] = []
  for (const value of picked || []) {
    if (list.includes(value)) continue
    list.push(value)
    added.push(value)
  }
  const granted: Record<string, Record<string, unknown[]>> = {
    ...((data?.[GRANTED_KEY] || {}) as Record<string, Record<string, unknown[]>>),
  }
  const fromSource = { ...(granted[choice.source] || {}) }
  fromSource[choice.target] = [...(fromSource[choice.target] || []), ...added]
  granted[choice.source] = fromSource
  return { [choice.target]: list, [GRANTED_KEY]: granted }
}

/**
 * The value a field shows, and whether it is derived.
 *
 * A field with `default_from` that the player has not set shows the value the
 * context worked out. Once they set it, their value shows, and `overridden`
 * says there is an automatic value they could return to.
 *
 * A plain field the player has not set shows its `default`. The formulas were
 * already using it, so an ability score read as 10 in every modifier while its
 * own box sat empty - the sheet and its arithmetic disagreeing about the same
 * number.
 */
export function fieldState(
  name: string,
  definition: PickField | null | undefined,
  data: Values | null | undefined,
  context: Values | null | undefined
): { value: unknown; derived: boolean; overridden: boolean } {
  const own = Object.prototype.hasOwnProperty.call(data || {}, name)
  const derivable = !!definition?.default_from
  let value = data?.[name]
  if (!own && derivable) value = context?.[name]
  else if (!own && definition && 'default' in definition) value = definition.default
  return {
    value,
    derived: derivable && !own,
    overridden: derivable && own,
  }
}
