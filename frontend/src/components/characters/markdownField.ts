import type { FieldDefinition } from './FieldRenderer'

/** Whether a field is a text area whose value is written in Markdown. */
export const isMarkdownField = (definition: FieldDefinition) =>
  definition.type === 'textarea' && definition.format === 'markdown'
