import { describe, expect, it } from 'vitest'
import { maskFences, mermaidSource } from './wikiFences'

// The fence shapes here mirror TestFencedCode in
// backend/tests/test_campaign_wiki_links.py: both sides must agree.
const masked = (body: string) => maskFences(body).text

describe('maskFences', () => {
  it.each([
    ['backticks', '```mermaid\nA[[B]]\n```'],
    ['tildes', '~~~\n[[Tilde]]\n~~~'],
    ['an indented fence', '  ```js\n  [[Indented]]\n  ```'],
    ['an unclosed fence', '```\n[[Unclosed]] runs to the end'],
    ['a longer fence around a shorter one', '````\n```\n[[Nested]]\n```\n````'],
    ['a fence closed only by its own character', '```\n~~~\n[[Mixed]]\n```'],
    ['a fence in a list item', '- ```\n  [[InAList]]\n  ```'],
    ['a fence in a numbered list item', '1. ```\n   [[InANumberedList]]\n   ```'],
    ['a fence in a blockquote', '> ```\n> [[InAQuote]]\n> ```'],
  ])('masks %s', (_name, body) => {
    expect(masked(body)).not.toContain('[[')
  })

  it.each([
    ['a list-item fence', '- ```\n  code\n  ```\n\n[[Out]]'],
    ['a blockquote fence', '> ```\n> code\n> ```\n\n[[Out]]'],
    ['inline code at the start of a line', '```inline``` code\n\n[[Out]]'],
    ['backticks mid-line', 'Mid-line ``` is not a fence\n\n[[Out]]'],
  ])('never swallows what follows %s', (_name, body) => {
    expect(masked(body)).toContain('[[Out]]')
  })

  it('closes a fence on a line ending in \\r\\n, as the backend does', () => {
    const text = masked('```\r\n[[Inside]]\r\n```\r\n[[Out]]\r\n')
    expect(text).not.toContain('[[Inside]]')
    expect(text).toContain('[[Out]]')
    // The \r is taken with the closing line, so only the \n follows the fence.
    expect(text).toMatch(/\uE001\n\[\[Out\]\]/)
  })

  // Lines end at \n alone, as in the backend's FENCE_RE (TestCrlfBodies in
  // backend/tests/test_wiki_line_endings.py has the same rows).
  it.each([
    ['U+2028', '\u2028'],
    ['U+2029', '\u2029'],
    ['a lone \\r', '\r'],
  ])('does not close a fence on a line ending in %s', (_name, end) => {
    expect(masked('```\n[[Inside]]\n```' + end + '[[After]]')).not.toContain('[[After]]')
  })

  it.each([
    ['U+2028', '\u2028'],
    ['U+2029', '\u2029'],
    ['a lone \\r', '\r'],
  ])('does not open a fence after %s', (_name, end) => {
    expect(masked('text' + end + '```\n[[Out]]\n')).toBe('text' + end + '```\n[[Out]]\n')
  })

  it('restores every fence exactly', () => {
    const body = 'a\n```\none\n```\nb [[x]]\n~~~\ntwo\n~~~\nc'
    const { text, restore } = maskFences(body)
    expect(text).not.toContain('one')
    expect(restore(text)).toBe(body)
  })

  it('leaves a body without fences alone', () => {
    const { text, restore } = maskFences('just [[text]]')
    expect(text).toBe('just [[text]]')
    expect(restore(text)).toBe('just [[text]]')
  })
})

describe('mermaidSource', () => {
  it('drops secret markers and keeps the text between them', () => {
    expect(mermaidSource('A --> B\n||B --> C||')).toBe('A --> B\nB --> C')
  })

  it("unescapes a player's escaped pipes", () => {
    expect(mermaidSource('A \\|\\|--o{ B : has')).toBe('A ||--o{ B : has')
  })

  it('leaves single pipes alone', () => {
    expect(mermaidSource('A -->|label| B')).toBe('A -->|label| B')
  })
})
