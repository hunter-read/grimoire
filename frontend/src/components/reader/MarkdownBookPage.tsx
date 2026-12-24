import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { splitFrontmatter } from '../../utils/frontmatter'
import { CODE_BLOCK_STYLE, MARKDOWN_BOOK_COMPONENTS } from './markdownBookComponents'

/**
 * One page of a `.md` book, drawn as Markdown. Raw HTML in the file is never
 * rendered, only shown as text.
 */
export default function MarkdownBookPage({ text, page }: { text: string; page: number }) {
  // Only a file's very start can hold frontmatter; elsewhere `---` is a rule.
  const { frontmatter, body } =
    page === 1 ? splitFrontmatter(text) : { frontmatter: null, body: text }
  return (
    // .wiki-markdown restores the list and paragraph spacing the app resets.
    <div
      data-selectable
      className="wiki-markdown"
      style={{
        maxWidth: 760,
        margin: '0 auto',
        overflowWrap: 'break-word',
        fontFamily: 'var(--font-body, system-ui), sans-serif',
        fontSize: 16,
        lineHeight: 1.7,
        color: 'var(--text)',
      }}
    >
      {frontmatter && <pre style={CODE_BLOCK_STYLE}>{frontmatter}</pre>}
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={MARKDOWN_BOOK_COMPONENTS}>
        {body}
      </ReactMarkdown>
    </div>
  )
}
