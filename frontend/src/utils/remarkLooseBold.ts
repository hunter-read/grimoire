import type { Nodes, Root, RootContent } from 'mdast'

// Bold with a space before its closing marks. The opening ones have to start a
// word, so neither asterisks standing alone (`2 ** 3`) nor the closing marks of
// other bold text are taken for them.
const LOOSE_BOLD = /(?<=^|[\s([{"'“‘])\*\*(?=[^\s*])([^*\n]*[^\s*])[ \t]+\*\*(?!\*)/g

/**
 * Remark plugin that reads `**Name: **` as bold. Markdown wants no space before
 * the closing marks, but editors such as Typora write one when a selection
 * ended in a space, and the file then showed its asterisks.
 */
export default function remarkLooseBold() {
  return (tree: Root) => embolden(tree)
}

function embolden(node: Nodes): void {
  if (!('children' in node)) return
  const parent = node as { children: Nodes[] }
  parent.children = parent.children.flatMap((child): Nodes[] => {
    if (child.type === 'text') return splitBold(child.value)
    embolden(child)
    return [child]
  })
}

function splitBold(value: string): RootContent[] {
  const parts: RootContent[] = []
  let last = 0
  for (const match of value.matchAll(LOOSE_BOLD)) {
    if (match.index > last) parts.push({ type: 'text', value: value.slice(last, match.index) })
    parts.push({ type: 'strong', children: [{ type: 'text', value: match[1] }] })
    last = match.index + match[0].length
    // The space inside the marks still separates the words around them.
    if (/^\S/.test(value.slice(last))) parts.push({ type: 'text', value: ' ' })
  }
  if (last < value.length) parts.push({ type: 'text', value: value.slice(last) })
  return parts
}
