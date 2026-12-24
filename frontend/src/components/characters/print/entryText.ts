import { entryOf } from '../entryRows'
import type { ContentTypeDefinition } from '../ContentEntryDetail'
import type { FieldDefinition } from '../FieldRenderer'
import type { SheetDocument } from '../LayoutRenderer'

type Values = Record<string, unknown>

export interface PrintedEntry {
  key: string
  name: string
  /** Its short properties - a spell's range, a weapon's damage. */
  facts: { label: string; value: string }[]
  /** Its longer text, with the field each part came from. */
  texts: { label: string; definition: FieldDefinition; value: string }[]
}

export interface PrintedGroup {
  field: string
  label: string
  entries: PrintedEntry[]
}

const hasValue = (value: unknown) =>
  value !== undefined &&
  value !== null &&
  value !== '' &&
  value !== false &&
  !(Array.isArray(value) && !value.length)

// A short property as text, or '' for one that has no short form: a table of
// levels, a link to another entry.
function factText(definition: FieldDefinition, value: unknown): string {
  if (value === true) return '✓'
  const options = definition.options || []
  const labelOf = (one: unknown) => {
    const match = options.find((option) => typeof option === 'object' && option.value === one)
    return String((typeof match === 'object' && match.label) || one)
  }
  if (Array.isArray(value)) {
    return value.every((one) => one === null || typeof one !== 'object')
      ? value.map(labelOf).join(', ')
      : ''
  }
  return typeof value === 'object' ? '' : labelOf(value)
}

function printedEntry(key: string, entry: Values, type: ContentTypeDefinition): PrintedEntry {
  const identity = type.identity_field || 'name'
  const printed: PrintedEntry = { key, name: String(entry.name || ''), facts: [], texts: [] }
  for (const [name, definition] of Object.entries(type.fields || {})) {
    const value = entry[name]
    if (name === identity || name === 'name' || !hasValue(value)) continue
    const label = definition.label || name
    if (definition.type === 'textarea') {
      printed.texts.push({ label, definition, value: String(value) })
    } else {
      const text = factText(definition, value)
      if (text) printed.facts.push({ label, value: text })
    }
  }
  return printed
}

/**
 * The full text of what the character picked from the catalog - spells, feats,
 * features - grouped by the field each was picked in.
 *
 * On the screen a pick opens to its whole entry; paper can't open, so the
 * print view offers these after the sheet. An entry with nothing longer than
 * what a row already shows is left out, one picked in two places comes once,
 * and so does nothing the sheet is hiding (`hidden`).
 */
export function printedEntries(
  document: SheetDocument | null | undefined,
  data: Values | undefined,
  entries: Record<string, unknown>,
  hidden: Set<string>
): PrintedGroup[] {
  const types = (document?.content_types || {}) as Record<string, ContentTypeDefinition>
  const seen = new Set<string>()
  const groups: PrintedGroup[] = []
  for (const [field, definition] of Object.entries(document?.fields || {})) {
    if (hidden.has(field)) continue
    if (definition.type !== 'content_list' && definition.type !== 'content_ref') continue
    const type = types[String(definition.content_type || '')]
    if (!type) continue
    const value = data?.[field]
    const rows: unknown[] = Array.isArray(value) ? value : [value]
    const printed: PrintedEntry[] = []
    rows.forEach((row, index) => {
      const entry = entryOf(row, entries)
      if (!entry) return
      const ref = (row as Values)._ref
      const key = ref ? String(ref) : `${field}:${index}`
      if (seen.has(key)) return
      const detail = printedEntry(key, entry, type)
      if (!detail.texts.length) return
      seen.add(key)
      printed.push(detail)
    })
    if (printed.length) {
      groups.push({
        field,
        label: definition.label || type.label_plural || field,
        entries: printed,
      })
    }
  }
  return groups
}
