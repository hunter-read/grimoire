import { useState, useCallback, useRef, useEffect } from 'react'
import { useTranslation } from 'react-i18next'
import { LuSearch, LuX } from 'react-icons/lu'
import api from '../../api'
import Spinner from '../Spinner'
import SnippetText from './SnippetText'
import type { ChangeEvent } from 'react'
import type { Schema } from '../../api'
import ReaderSidebarShell from './ReaderSidebarShell'

interface Props {
  bookId: string
  /** Jumps to a hit, passing the query so the page can highlight it. */
  onGoToPage: (page: number, query?: string) => void
  onClose: () => void
}

export default function SearchSidebar({ bookId, onGoToPage, onClose }: Props) {
  const { t } = useTranslation()
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<Schema<'SearchResponse'> | null>(null)
  const [searching, setSearching] = useState(false)
  const timerRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const inputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    inputRef.current?.focus()
  }, [])

  const doSearch = useCallback(
    (q: string) => {
      if (q.length < 2) {
        setResults(null)
        return
      }
      setSearching(true)
      api
        .get(`/search?q=${encodeURIComponent(q)}&book_id=${bookId}`)
        .then((r) => {
          setResults(r)
          setSearching(false)
        })
        .catch(() => setSearching(false))
    },
    [bookId]
  )

  const handleInput = (e: ChangeEvent<HTMLInputElement>) => {
    const v = e.target.value
    setQuery(v)
    clearTimeout(timerRef.current)
    timerRef.current = setTimeout(() => doSearch(v), 350)
  }

  return (
    <ReaderSidebarShell overflowHidden label={t('common.search')}>
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 8,
          padding: '10px 14px',
          borderBottom: '1px solid var(--border)',
        }}
      >
        <LuSearch size={15} color="var(--text-muted)" aria-hidden="true" />
        <input
          id="search-sidebar-input"
          ref={inputRef}
          type="text"
          value={query}
          onChange={handleInput}
          onKeyDown={(e) => {
            // The reader leaves keys typed into a field alone, and this one has
            // the focus from the start.
            if (e.key === 'Escape') onClose()
          }}
          aria-label={t('searchSidebar.ariaLabel')}
          placeholder={t('searchSidebar.placeholder')}
          style={{
            flex: 1,
            fontSize: 14,
            background: 'transparent',
            border: 'none',
            outline: 'none',
            color: 'var(--text)',
          }}
        />
        {searching && <Spinner size={14} />}
        <button
          onClick={onClose}
          aria-label={t('searchSidebar.closeSearch')}
          style={{
            background: 'none',
            border: 'none',
            cursor: 'pointer',
            color: 'var(--text-muted)',
            display: 'flex',
          }}
        >
          <LuX size={15} aria-hidden="true" />
        </button>
      </div>
      <div style={{ flex: 1, minHeight: 0, overflowY: 'auto', padding: 8 }}>
        {results && results.total === 0 && (
          <div
            style={{ padding: 20, textAlign: 'center', color: 'var(--text-muted)', fontSize: 14 }}
          >
            {t(results.common_words_only ? 'searchSidebar.commonWords' : 'searchSidebar.noResults')}
          </div>
        )}
        {results &&
          results.results.map((r, i) => (
            <button
              key={i}
              onClick={() => onGoToPage(r.page_number, query)}
              style={{
                display: 'block',
                width: '100%',
                textAlign: 'left',
                background: 'none',
                border: '1px solid var(--border)',
                borderRadius: 6,
                padding: '8px 10px',
                marginBottom: 6,
                cursor: 'pointer',
                color: 'var(--text)',
              }}
              onMouseEnter={(e) => (e.currentTarget.style.background = 'var(--bg-card-hover)')}
              onMouseLeave={(e) => (e.currentTarget.style.background = 'none')}
            >
              <div style={{ fontSize: 13, color: 'var(--gold-dim)', marginBottom: 4 }}>
                p. {r.page_number}
              </div>
              <div style={{ fontSize: 13, color: 'var(--text-dim)', lineHeight: 1.5 }}>
                <SnippetText snippet={r.snippet} />
              </div>
            </button>
          ))}
        {!results && query.length < 2 && (
          <div
            style={{ padding: 20, textAlign: 'center', color: 'var(--text-muted)', fontSize: 13 }}
          >
            {t('searchSidebar.typeToSearch')}
          </div>
        )}
      </div>
    </ReaderSidebarShell>
  )
}
