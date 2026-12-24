import type { ReactNode } from 'react'

/**
 * The two Markdown marks a changelog line uses, `**bold**` and `` `code` ``, as
 * elements. Everything else is left as text: a line is one plain sentence.
 */
export function inlineMarks(text: string): ReactNode[] {
  return text.split(/(\*\*[^*]+\*\*|`[^`]+`)/).map((part, i) => {
    // Splitting on a group puts the marked parts at the odd places.
    if (i % 2 === 0) return part
    if (part.startsWith('`')) return <code key={i}>{part.slice(1, -1)}</code>
    return <strong key={i}>{inlineMarks(part.slice(2, -2))}</strong>
  })
}
