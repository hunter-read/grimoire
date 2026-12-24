import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

interface MarkdownLinkProps {
  href?: string
  unnamed?: boolean
  children?: ReactNode
}

/**
 * A link in a `.md` book. Only a full address leads anywhere: a link to a
 * neighbouring file or to a heading would resolve against the reader's own URL,
 * so it stays plain text. An `unnamed` link, such as one around an image without
 * a description, shows its address.
 */
export default function MarkdownLink({ href, unnamed, children }: MarkdownLinkProps) {
  const { t } = useTranslation()
  if (!href || !/^(https?:\/\/|mailto:)/i.test(href)) return <>{children}</>
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      style={{ textDecoration: 'underline', textUnderlineOffset: 2 }}
    >
      {unnamed ? href : children}
      {/* The space is hidden too, or it would show before a full stop. Not
          selectable, so it stays out of copied text and bookmarks. */}
      <span className="sr-only" style={{ userSelect: 'none' }}>
        {' '}
        {t('a11y.opensInNewTab')}
      </span>
    </a>
  )
}
