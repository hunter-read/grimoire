import type { ReactNode } from 'react'
import { useTranslation } from 'react-i18next'

/**
 * A link in a `.md` book. Only a full address leads anywhere: a link to a
 * neighbouring file or to a heading would resolve against the reader's own URL,
 * so it stays plain text.
 */
export default function MarkdownLink({ href, children }: { href?: string; children?: ReactNode }) {
  const { t } = useTranslation()
  if (!href || !/^(https?:\/\/|mailto:)/i.test(href)) return <>{children}</>
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      style={{ textDecoration: 'underline', textUnderlineOffset: 2 }}
    >
      {children}
      {/* The space is hidden too, or it would show before a full stop. */}
      <span className="sr-only"> {t('a11y.opensInNewTab')}</span>
    </a>
  )
}
