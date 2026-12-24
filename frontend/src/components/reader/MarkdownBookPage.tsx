import { memo } from 'react'
import { useTranslation } from 'react-i18next'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { splitFrontmatter } from '../../utils/frontmatter'
import remarkLineBreaks from '../../utils/remarkLineBreaks'
import { CODE_BLOCK_STYLE, MARKDOWN_BOOK_COMPONENTS } from './markdownBookComponents'

/**
 * One page of a `.md` book, drawn as Markdown. Raw HTML in the file is never
 * rendered, only shown as text.
 *
 * Memoized because the reader re-renders on every text selection, and a long
 * page is slow to parse.
 */
function MarkdownBookPage({ text, page }: { text: string; page: number }) {
  const { t } = useTranslation()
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
      <ReactMarkdown
        remarkPlugins={[remarkGfm, remarkLineBreaks]}
        // The heading over the footnotes, read by screen readers only.
        remarkRehypeOptions={{ footnoteLabel: t('campaignDetail.tabs.notes') }}
        components={MARKDOWN_BOOK_COMPONENTS}
      >
        {body}
      </ReactMarkdown>
    </div>
  )
}

export default memo(MarkdownBookPage)
