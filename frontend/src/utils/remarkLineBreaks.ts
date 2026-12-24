import type { Break, Nodes, Root, Text } from 'mdast'

/**
 * Remark plugin that keeps a single line break inside a paragraph, the way
 * Obsidian does, where plain Markdown joins the lines with a space. A stat block
 * written one property to a line depends on it.
 */
export default function remarkLineBreaks() {
  return (tree: Root) => splitLines(tree)
}

function splitLines(node: Nodes): void {
  if (!('children' in node)) return
  const parent = node as { children: Nodes[] }
  parent.children = parent.children.flatMap((child): Nodes[] => {
    if (child.type === 'text') return breakText(child)
    splitLines(child)
    return [child]
  })
}

function breakText(node: Text): (Text | Break)[] {
  const lines = node.value.split('\n')
  if (lines.length === 1) return [node]
  return lines.flatMap((value, i) => {
    const line: (Text | Break)[] = value ? [{ type: 'text', value }] : []
    return i > 0 ? [{ type: 'break' }, ...line] : line
  })
}
