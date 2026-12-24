// What a line of a YAML block can look like: blank, indented under the line
// above, a `- item`, or a `key:`. Prose and headings between two horizontal
// rules are none of these, so they stay in the body.
const YAML_LINE_RE = /^(?:\s|$|- |[^\s:#-][^:]*:(?:\s|$))/

/** Splits a Markdown file's YAML frontmatter, if it opens with some, from its body. */
export function splitFrontmatter(text: string): { frontmatter: string | null; body: string } {
  const none = { frontmatter: null, body: text }
  const lines = text.split('\n')
  if (lines[0].trimEnd() !== '---' || !lines[1]?.trim()) return none
  for (let i = 1; i < lines.length; i++) {
    if (lines[i].trimEnd() === '---') {
      return {
        frontmatter: lines.slice(1, i).join('\n'),
        body: lines.slice(i + 1).join('\n'),
      }
    }
    if (!YAML_LINE_RE.test(lines[i])) return none
  }
  return none
}
