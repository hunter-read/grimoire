// A `---` block opening the file whose first line is a `key:`. Without that
// check a file that simply starts with a horizontal rule would lose its text up
// to the next one.
const FRONTMATTER_RE = /^---[ \t]*\n([\w-]+:[\s\S]*?)\n---[ \t]*(?:\n|$)/

/** Splits a Markdown file's YAML frontmatter, if it opens with some, from its body. */
export function splitFrontmatter(text: string): { frontmatter: string | null; body: string } {
  const match = FRONTMATTER_RE.exec(text)
  if (!match) return { frontmatter: null, body: text }
  return { frontmatter: match[1], body: text.slice(match[0].length) }
}
