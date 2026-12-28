import { useTranslation } from 'react-i18next'
import type { TocNode } from './TocEntry'

interface MarkdownContentsProps {
  toc: TocNode[]
  onSelect: (node: TocNode) => void
}

/** A Markdown book's headings as links, drawn where the file says `[TOC]`. */
export default function MarkdownContents({ toc, onSelect }: MarkdownContentsProps) {
  const { t } = useTranslation()
  if (toc.length === 0) return null

  const list = (nodes: TocNode[]) => (
    <ul style={{ listStyle: 'none', margin: 0, paddingLeft: nodes === toc ? 0 : 18 }}>
      {nodes.map((node) => (
        <li key={`${node.page}-${node.position}`}>
          <button
            type="button"
            onClick={() => onSelect(node)}
            style={{
              background: 'none',
              border: 'none',
              padding: 0,
              font: 'inherit',
              color: 'var(--text)',
              textAlign: 'left',
              textDecoration: 'underline',
              textUnderlineOffset: 2,
              cursor: 'pointer',
            }}
          >
            {node.title}
          </button>
          {node.children.length > 0 && list(node.children)}
        </li>
      ))}
    </ul>
  )

  return (
    <nav aria-label={t('toc.sidebarTitle')} style={{ margin: '0 0 0.75em' }}>
      {list(toc)}
    </nav>
  )
}
