import type { Break, Nodes, Root, Text } from 'mdast'

const BR_TAGS = /^(?:\s*<br\s*\/?>)+\s*$/i

/**
 * Remark plugin that keeps a single line break inside a paragraph, the way
 * Obsidian does, where plain Markdown joins the lines with a space. A stat block
 * written one property to a line depends on it.
 *
 * A `<br>` is a line break too. It is the only way to write one in a table cell,
 * and raw HTML is otherwise shown as text.
 */
export default function remarkLineBreaks() {
  return (tree: Root) => splitLines(tree)
}

function splitLines(node: Nodes): void {
  if (!('children' in node)) return
  const parent = node as { children: Nodes[] }
  parent.children = parent.children.flatMap((child, i, siblings): Nodes[] => {
    if (child.type === 'text') {
      // The end of the line a `<br>` stands on is not a second break.
      const afterBr = i > 0 && isBr(siblings[i - 1])
      return breakText(afterBr ? { ...child, value: child.value.replace(/^\n/, '') } : child)
    }
    if (isBr(child)) return child.value.match(/<br/gi)!.map((): Break => ({ type: 'break' }))
    splitLines(child)
    return [child]
  })
}

function isBr(node: Nodes): node is Extract<Nodes, { type: 'html' }> {
  return node.type === 'html' && BR_TAGS.test(node.value)
}

function breakText(node: Text): (Text | Break)[] {
  const lines = node.value.split('\n')
  if (lines.length === 1) return [node]
  return lines.flatMap((value, i) => {
    const line: (Text | Break)[] = value ? [{ type: 'text', value }] : []
    return i > 0 ? [{ type: 'break' }, ...line] : line
  })
}
