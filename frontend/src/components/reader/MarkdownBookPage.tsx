import { memo, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import ReactMarkdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { splitFrontmatter } from '../../utils/frontmatter'
import remarkLineBreaks from '../../utils/remarkLineBreaks'
import remarkLooseBold from '../../utils/remarkLooseBold'
import remarkTocMarker from '../../utils/remarkTocMarker'
import { CODE_BLOCK_STYLE, MARKDOWN_BOOK_COMPONENTS } from './markdownBookComponents'
import MarkdownContents from './MarkdownContents'
import type { TocNode } from './TocEntry'

interface MarkdownBookPageProps {
  text: string
  page: number
  /** The book's headings, for a `[TOC]` line in the file. */
  toc: TocNode[]
  onSelectHeading: (node: TocNode) => void
}

/**
 * One page of a `.md` book, drawn as Markdown. Raw HTML in the file is never
 * rendered, only shown as text.
 *
 * Memoized because the reader re-renders on every text selection, and a long
 * page is slow to parse.
 */
function MarkdownBookPage({ text, page, toc, onSelectHeading }: MarkdownBookPageProps) {
  const { t } = useTranslation()
  const components = useMemo<Components>(
    () => ({
      ...MARKDOWN_BOOK_COMPONENTS,
      nav: () => <MarkdownContents toc={toc} onSelect={onSelectHeading} />,
    }),
    [toc, onSelectHeading]
  )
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
        remarkPlugins={[remarkGfm, remarkTocMarker, remarkLooseBold, remarkLineBreaks]}
        // The heading over the footnotes, read by screen readers only.
        remarkRehypeOptions={{ footnoteLabel: t('campaignDetail.tabs.notes') }}
        components={components}
      >
        {body}
      </ReactMarkdown>
    </div>
  )
}

export default memo(MarkdownBookPage)
