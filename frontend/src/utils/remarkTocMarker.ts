import type { Root } from 'mdast'

const MARKER = /^\[(?:TOC|\[TOC\])\]$/i

/**
 * Remark plugin that turns a `[TOC]` line, which many Markdown editors fill with
 * the file's headings, into an empty `<nav>` for the page to draw them in.
 */
export default function remarkTocMarker() {
  return (tree: Root) => {
    for (const node of tree.children) {
      if (node.type !== 'paragraph' || node.children.length !== 1) continue
      const [only] = node.children
      if (only.type !== 'text' || !MARKER.test(only.value.trim())) continue
      node.children = []
      node.data = { hName: 'nav' }
    }
  }
}
