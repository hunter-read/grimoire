import type { ReactNode } from 'react'
import FieldRenderer from './FieldRenderer'
import type { FieldDefinition } from './FieldRenderer'
import { isMarkdownField } from './markdownField'

/** A content type as a schema declares it: its fields and how an entry reads. */
export interface ContentTypeDefinition {
  label?: string
  label_plural?: string
  identity_field?: string
  compact_display?: string
  filter_depends?: Record<string, string>
  fields?: Record<string, FieldDefinition>
  [key: string]: unknown
}

/** A content_ref/content_list field's definition - the keys those fields read. */
export interface ContentFieldDefinition extends FieldDefinition {
  allow_freeform?: boolean
  per_entry_fields?: Record<string, FieldDefinition>
  // Values worked out for each row, read as `row.<name>`: name -> formula.
  row_computed?: Record<string, string | { formula: string }>
  display_columns?: (string | { key: string; label?: string })[]
}

export interface ContentEntryDetailProps {
  // A catalog entry, or anything carrying an entry's values under `data`.
  entry: { data?: Record<string, unknown> }
  typeDefinition: ContentTypeDefinition
  // Leave out fields the entry has no value for. A compendium entry is read,
  // not filled in, and a stat block's dozen empty resistances are noise.
  hideEmpty?: boolean
  // Fields to leave out whatever they hold.
  omit?: string[]
  // Draws a field's plain text, in place of the text itself.
  renderText?: (name: string, definition: FieldDefinition, text: string) => ReactNode
}

const isEmpty = (value: unknown) =>
  value === undefined ||
  value === null ||
  value === '' ||
  (Array.isArray(value) && value.length === 0)

// Past this a value wraps in its cell, with the rest of the row empty beside it.
const LONG_VALUE = 40
// Text or a list of texts: a row of objects or a stored id is not what is shown.
const isLong = (value: unknown) =>
  [value].flat().every((item) => typeof item === 'string') && String(value).length > LONG_VALUE

/**
 * One entry, rendered read-only through the same FieldRenderer the sheet uses.
 *
 * Deliberately not a second renderer: a content type is a field schema applied
 * to catalog entries, so the component that draws a character's fields draws an
 * entry's too.
 */
export default function ContentEntryDetail({
  entry,
  typeDefinition,
  hideEmpty = false,
  omit = [],
  renderText,
}: ContentEntryDetailProps) {
  const fields = typeDefinition.fields || {}
  const identity = typeDefinition.identity_field || 'name'

  return (
    <div
      style={{
        margin: '6px 0 0',
        padding: 12,
        border: '1px solid var(--border)',
        borderRadius: 8,
        background: 'var(--bg-deep)',
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fill, minmax(160px, 1fr))',
        gap: 10,
      }}
    >
      {Object.entries(fields)
        // The name is already the row's heading; repeating it wastes a cell.
        .filter(([name]) => name !== identity && !omit.includes(name))
        .filter(([name]) => !hideEmpty || !isEmpty(entry.data?.[name]))
        .map(([name, definition]) => (
          <div
            key={name}
            // A text area spans the row and keeps its paragraphs. Markdown makes
            // its own, and would show the line breaks between them twice.
            style={
              definition.type === 'textarea'
                ? {
                    gridColumn: '1 / -1',
                    maxWidth: 'var(--gc-read-measure, none)',
                    whiteSpace: isMarkdownField(definition) ? undefined : 'pre-wrap',
                  }
                : hideEmpty && isLong(entry.data?.[name])
                  ? { gridColumn: '1 / -1' }
                  : undefined
            }
          >
            <FieldRenderer
              name={name}
              definition={definition}
              value={entry.data?.[name]}
              readOnly
              renderText={renderText && ((text) => renderText(name, definition, text))}
            />
          </div>
        ))}
    </div>
  )
}
