import { isValidElement, type CSSProperties, type HTMLAttributes, type ReactNode } from 'react'
import type { Components } from 'react-markdown'
import type { Element } from 'hast'
import { TABLE_WHOLE_WORDS } from '../../utils/tableWords'
import MarkdownLink from './MarkdownLink'

const CODE_FONT = 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace'

export const CODE_BLOCK_STYLE: CSSProperties = {
  background: 'var(--bg-card)',
  border: '1px solid var(--border)',
  borderRadius: 8,
  padding: 12,
  margin: '0 0 0.75em',
  overflowX: 'auto',
  fontFamily: CODE_FONT,
  fontSize: 14,
  lineHeight: 1.5,
}

const cell: CSSProperties = {
  border: '1px solid var(--border)',
  padding: '6px 10px',
  verticalAlign: 'top',
}

const HEADING_SIZES = { h1: 28, h2: 23, h3: 19, h4: 17, h5: 16, h6: 15 }

// The app styles h1-h4 only; spelled out so h5 and h6 match them.
const HEADING_STYLE: CSSProperties = {
  fontFamily: "'Cinzel', serif",
  fontWeight: 600,
  color: 'var(--gold)',
  letterSpacing: '0.02em',
  lineHeight: 1.3,
  margin: '1.2em 0 0.5em',
  // Room above a heading the contents scrolled to.
  scrollMarginTop: 16,
}

// The book's title is the page's h1, so a file's own headings are announced one
// level further down. The tag, and so the look, stays what the file wrote.
function heading(Tag: keyof typeof HEADING_SIZES) {
  const level = Math.min(Number(Tag.slice(1)) + 1, 6)
  return function MarkdownHeading({ className, children }: HTMLAttributes<HTMLHeadingElement>) {
    // Only the heading over the footnotes has a class, which hides it from sight.
    return (
      <Tag
        aria-level={level}
        className={className}
        style={className ? undefined : { ...HEADING_STYLE, fontSize: HEADING_SIZES[Tag] }}
      >
        {children}
      </Tag>
    )
  }
}

/** Whether an element holds any text, counting an image's description. */
function hasName(node: Element | undefined): boolean {
  return !!node?.children.some((child) => {
    if (child.type === 'text') return !!child.value.trim()
    if (child.type !== 'element') return false
    return child.tagName === 'img' ? !!child.properties.alt : hasName(child)
  })
}

/** How a `.md` book's Markdown is drawn. */
export const MARKDOWN_BOOK_COMPONENTS: Components = {
  h1: heading('h1'),
  h2: heading('h2'),
  h3: heading('h3'),
  h4: heading('h4'),
  h5: heading('h5'),
  h6: heading('h6'),
  a: ({ node, href, children }) =>
    // The arrow back from a footnote has nowhere to go, as same-page links don't.
    node?.properties.dataFootnoteBackref !== undefined ? null : (
      <MarkdownLink href={href} unnamed={!hasName(node)}>
        {children}
      </MarkdownLink>
    ),
  // Shown as its description: fetching it would tell another site who is
  // reading, and a path beside the file is not one the server serves.
  img: ({ alt }) => <span>{alt}</span>,
  table: ({ children }) => (
    <div style={{ overflowX: 'auto', margin: '0 0 0.75em' }}>
      <table
        style={{ ...TABLE_WHOLE_WORDS, borderCollapse: 'collapse', width: '100%', fontSize: 15 }}
      >
        {children}
      </table>
    </div>
  ),
  // `style` carries the column alignment the table asked for.
  th: ({ children, style }) => (
    <th style={{ ...cell, textAlign: 'left', fontWeight: 600, ...style }}>{children}</th>
  ),
  td: ({ children, style }) => <td style={{ ...cell, ...style }}>{children}</td>,
  blockquote: ({ children }) => (
    <blockquote
      style={{
        borderLeft: '3px solid var(--border)',
        margin: '0 0 0.75em',
        padding: '2px 14px',
        color: 'var(--text-dim)',
      }}
    >
      {children}
    </blockquote>
  ),
  hr: () => <hr style={{ border: 0, borderTop: '1px solid var(--border)', margin: '1.5em 0' }} />,
  // Takes the text out of the fence's own <code>, which is styled as inline code.
  pre: ({ children }) => (
    <pre style={CODE_BLOCK_STYLE}>
      {isValidElement<{ children?: ReactNode }>(children) ? children.props.children : children}
    </pre>
  ),
  code: ({ children }) => (
    <code style={{ fontFamily: CODE_FONT, fontSize: '0.9em' }}>{children}</code>
  ),
}
