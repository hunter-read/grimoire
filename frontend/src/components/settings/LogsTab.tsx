import { useState, useEffect, useRef, useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { useSearchParams } from 'react-router-dom'
import { LuPause, LuPlay, LuSearch, LuArrowDown } from 'react-icons/lu'
import api from '../../api'
import type { Schema } from '../../api'
import useIdleAwareInterval from '../../hooks/useIdleAwareInterval'
import useLiveUpdates, { useIsLive } from '../../hooks/useLiveUpdates'
import LogRow from './LogRow'
import LogUserFilter from './LogUserFilter'
import { ghostBtnStyle } from './settingsButtons'

type LogEntry = Schema<'LogEntry'>
type LogsResponse = Schema<'LogsResponse'>

const LEVELS = ['debug', 'info', 'warning', 'error', 'critical']

const INITIAL_LIMIT = 1000

/** How often the count of new live lines may be announced. */
export const ANNOUNCE_MS = 10000

function isAtBottom(el: HTMLElement, threshold = 40) {
  return el.scrollHeight - el.scrollTop - el.clientHeight <= threshold
}

// One /logs request. `user` narrows it to that user's lines (issue #576).
function fetchLogs(params: Record<string, string | number>, user: string) {
  const query = new URLSearchParams(
    Object.entries({ ...params, ...(user ? { user } : {}) }).map(([k, v]) => [k, String(v)])
  )
  return api.get(`/logs?${query}`) as Promise<LogsResponse>
}

export default function LogsTab() {
  const { t } = useTranslation()
  const [level, setLevel] = useState('info')
  const [search, setSearch] = useState('')
  const [entries, setEntries] = useState<LogEntry[]>([])
  const [total, setTotal] = useState(0)
  const [live, setLive] = useState(true)
  const [loadingMore, setLoadingMore] = useState(false)
  const [pinned, setPinned] = useState(true)
  const [error, setError] = useState<string | null>(null)
  // The user filter lives in the URL, so a user's row can link straight here.
  const [searchParams, setSearchParams] = useSearchParams()
  const user = searchParams.get('user') ?? ''
  const [users, setUsers] = useState<string[]>([])

  const containerRef = useRef<HTMLDivElement>(null)
  const sentinelRef = useRef<HTMLDivElement>(null)
  const scrollAnchorRef = useRef<number | null>(null)
  const levelRef = useRef(level)
  const userRef = useRef(user)
  const lastSeqRef = useRef(0) // max_seq from last successful fetch; poll cursor
  const liveRef = useRef(live)
  // Live lines are not read aloud one by one - at one poll a second that would
  // drown out everything else. Their count is gathered and said at most every
  // ANNOUNCE_MS instead, and nothing at all while paused.
  const newSinceAnnounceRef = useRef(0)
  const [newEntriesMessage, setNewEntriesMessage] = useState('')

  useEffect(() => {
    levelRef.current = level
  }, [level])
  useEffect(() => {
    userRef.current = user
  }, [user])

  const setUser = useCallback(
    (next: string) =>
      setSearchParams(
        (prev) => {
          const params = new URLSearchParams(prev)
          if (next) params.set('user', next)
          else params.delete('user')
          return params
        },
        { replace: true }
      ),
    [setSearchParams]
  )

  const scrollToBottom = useCallback(() => {
    const el = containerRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [])

  useEffect(() => {
    const anchor = scrollAnchorRef.current
    if (!anchor) return
    const el = containerRef.current
    if (el) el.scrollTop = el.scrollTop + (el.scrollHeight - anchor)
    scrollAnchorRef.current = null
  })

  useEffect(() => {
    if (pinned) scrollToBottom()
  }, [entries, pinned, scrollToBottom])

  useEffect(() => {
    let cancelled = false
    setEntries([])
    setTotal(0)
    lastSeqRef.current = 0
    setPinned(true)
    setError(null)

    fetchLogs({ level, limit: INITIAL_LIMIT, offset: 0 }, user)
      .then((data) => {
        if (cancelled) return
        setEntries(data.entries)
        setTotal(data.total)
        setUsers(data.users ?? [])
        lastSeqRef.current = data.max_seq ?? 0
      })
      .catch((e: unknown) => {
        if (!cancelled) setError((e as Error)?.message ?? 'Failed to load logs')
      })

    return () => {
      cancelled = true
    }
  }, [level, user])

  // One live-tail poll. Never rejects: a missed poll is retried on the next tick.
  const pollLive = async () => {
    if (!liveRef.current) return
    const seq = lastSeqRef.current
    if (seq === 0) return
    try {
      const data = await fetchLogs(
        { level: levelRef.current, limit: INITIAL_LIMIT, after_seq: seq },
        userRef.current
      )
      if (!data.entries.length) return
      newSinceAnnounceRef.current += data.entries.length
      setEntries((prev) => [...prev, ...data.entries])
      setTotal(data.total)
      setUsers(data.users ?? [])
      lastSeqRef.current = data.max_seq
    } catch {
      // A missed poll is retried on the next tick.
    }
  }

  // Told when there are new lines, or asking every second without live updates.
  // Live tailing stops while nobody is using the tab and catches up on return.
  const told = useIsLive()
  useLiveUpdates((event) => event.type === 'logs.changed', pollLive, { whileActive: true })
  useIdleAwareInterval(() => void pollLive(), told ? null : 1000)

  // Resumed after a pause: the lines that came meanwhile, without waiting to be
  // told of another.
  const pollLiveRef = useRef(pollLive)
  pollLiveRef.current = pollLive
  useEffect(() => {
    liveRef.current = live
    if (live) void pollLiveRef.current()
  }, [live])

  useEffect(() => {
    const id = setInterval(() => {
      const count = newSinceAnnounceRef.current
      if (!count) return
      newSinceAnnounceRef.current = 0
      setNewEntriesMessage(t('a11y.settingsAdmin.newLogEntries', { count }))
    }, ANNOUNCE_MS)
    return () => clearInterval(id)
  }, [t])

  const totalRef = useRef(0)
  const entriesLenRef = useRef(0)
  useEffect(() => {
    totalRef.current = total
  }, [total])
  useEffect(() => {
    entriesLenRef.current = entries.length
  }, [entries.length])

  const loadOlder = useCallback(async () => {
    if (loadingMore) return
    const currentTotal = totalRef.current
    const currentLen = entriesLenRef.current
    const olderCount = currentTotal - currentLen
    if (olderCount <= 0) return

    setLoadingMore(true)
    const el = containerRef.current
    if (el) scrollAnchorRef.current = el.scrollHeight

    try {
      const pageSize = Math.min(500, olderCount)
      const data = await fetchLogs(
        { level: levelRef.current, limit: pageSize, offset: currentLen },
        userRef.current
      )
      setEntries((prev) => [...data.entries, ...prev])
      setTotal(data.total)
    } catch {
      // Scrolling up again retries the page.
    }
    setLoadingMore(false)
  }, [loadingMore])

  useEffect(() => {
    const sentinel = sentinelRef.current
    const container = containerRef.current
    if (!sentinel || !container) return
    const observer = new IntersectionObserver(
      ([e]) => {
        if (e.isIntersecting) void loadOlder()
      },
      { root: container, threshold: 0 }
    )
    observer.observe(sentinel)
    return () => observer.disconnect()
  }, [loadOlder])

  const handleScroll = useCallback(() => {
    const el = containerRef.current
    if (!el) return
    setPinned(isAtBottom(el))
  }, [])

  const filtered = search
    ? entries.filter((e) => e.message.toLowerCase().includes(search.toLowerCase()))
    : entries

  const hasOlder = total > entries.length

  return (
    <div>
      <div
        role="toolbar"
        aria-label={t('logs.toolbarAriaLabel')}
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 10,
          marginBottom: 14,
          flexWrap: 'wrap',
        }}
      >
        <div
          role="group"
          aria-label={t('logs.levelGroupAriaLabel')}
          style={{
            display: 'flex',
            border: '1px solid var(--border)',
            borderRadius: 6,
            overflow: 'hidden',
          }}
        >
          {LEVELS.map((l, idx) => (
            <button
              key={l}
              onClick={() => setLevel(l)}
              aria-pressed={level === l}
              aria-label={t('logs.showLevelAbove', { level: l })}
              style={{
                padding: '6px 14px',
                fontSize: 12,
                cursor: 'pointer',
                border: 'none',
                borderRight: idx < LEVELS.length - 1 ? '1px solid var(--border)' : 'none',
                background: level === l ? 'var(--bg-card-hover)' : 'var(--bg-card)',
                color: level === l ? 'var(--gold)' : 'var(--text-dim)',
                textTransform: 'uppercase',
                fontFamily: 'monospace',
                transition: 'background 0.15s, color 0.15s',
              }}
            >
              {l}
            </button>
          ))}
        </div>

        <button
          onClick={() => setLive((v) => !v)}
          // One name and a pressed state: "Live updates, pressed". The visible
          // word flips between Live and Paused for sighted users.
          aria-pressed={live}
          aria-label={t('a11y.settingsAdmin.liveUpdates')}
          style={{
            display: 'inline-flex',
            alignItems: 'center',
            gap: 6,
            padding: '6px 14px',
            borderRadius: 6,
            fontSize: 13,
            cursor: 'pointer',
            background: live ? 'rgba(80,180,80,0.12)' : 'var(--bg-card)',
            border: `1px solid ${live ? 'rgba(80,180,80,0.4)' : 'var(--border)'}`,
            color: live ? '#6fcf6f' : 'var(--text-dim)',
            transition: 'background-color 0.15s, border-color 0.15s, color 0.15s',
          }}
        >
          {live ? (
            <LuPause size={13} aria-hidden="true" />
          ) : (
            <LuPlay size={13} aria-hidden="true" />
          )}
          <span>{live ? t('logs.liveButton') : t('logs.pausedButton')}</span>
        </button>

        <LogUserFilter value={user} users={users} onChange={setUser} />

        <div style={{ position: 'relative', flex: 1, minWidth: 180 }}>
          <LuSearch
            size={13}
            aria-hidden="true"
            style={{
              position: 'absolute',
              left: 10,
              top: '50%',
              transform: 'translateY(-50%)',
              color: 'var(--text-muted)',
              pointerEvents: 'none',
            }}
          />
          <input
            id="logs-search"
            type="search"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder={t('logs.searchPlaceholder')}
            aria-label={t('logs.searchAriaLabel')}
            style={{
              width: '100%',
              boxSizing: 'border-box',
              paddingLeft: 30,
              paddingRight: 10,
              paddingTop: 6,
              paddingBottom: 6,
              fontSize: 13,
              borderRadius: 6,
              background: 'var(--bg-card)',
              border: '1px solid var(--border-control)',
              color: 'var(--text)',
              outline: 'none',
            }}
          />
        </div>
      </div>

      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {live ? newEntriesMessage : ''}
      </div>

      {error && (
        <div role="alert" style={{ marginBottom: 12, fontSize: 13, color: 'var(--danger)' }}>
          {error}
        </div>
      )}

      <div style={{ position: 'relative' }}>
        <div
          ref={containerRef}
          role="log"
          aria-label={t('logs.logOutputAriaLabel')}
          // A log is a live region by default; switched off here, since the
          // tail adds lines every second. The status below counts them.
          aria-live="off"
          tabIndex={0}
          onScroll={handleScroll}
          style={{
            background: 'var(--bg-deep)',
            border: '1px solid var(--border)',
            borderRadius: 8,
            height: 480,
            overflowY: 'auto',
            overflowX: 'hidden',
            outline: 'none',
          }}
          onFocus={(e) => {
            e.currentTarget.style.boxShadow = '0 0 0 2px var(--gold)'
          }}
          onBlur={(e) => {
            e.currentTarget.style.boxShadow = 'none'
          }}
        >
          <div ref={sentinelRef} style={{ height: 1 }} aria-hidden="true" />

          {loadingMore && (
            <div
              role="status"
              aria-label={t('logs.loadingOlderAriaLabel')}
              style={{
                padding: '6px 12px',
                fontSize: 11,
                color: 'var(--text-muted)',
                fontFamily: 'monospace',
              }}
            >
              {t('logs.loadingOlder')}
            </div>
          )}

          {hasOlder && !loadingMore && (
            <div
              style={{
                padding: '4px 12px',
                fontSize: 11,
                color: 'var(--text-muted)',
                fontFamily: 'monospace',
                borderBottom: '1px solid var(--border)',
              }}
            >
              {t('logs.olderEntries', { count: total - entries.length })}
            </div>
          )}

          {filtered.length === 0 ? (
            <div
              role="status"
              style={{ padding: 24, fontSize: 13, color: 'var(--text-muted)', textAlign: 'center' }}
            >
              {search ? (
                t('logs.noEntriesMatch', { query: search })
              ) : user ? (
                <div
                  style={{
                    display: 'flex',
                    flexDirection: 'column',
                    alignItems: 'center',
                    gap: 12,
                  }}
                >
                  <span>{t('logs.noEntriesUser', { user, level })}</span>
                  <button type="button" onClick={() => setUser('')} style={ghostBtnStyle}>
                    {t('logs.showAllUsers')}
                  </button>
                </div>
              ) : (
                <span>{t('logs.noEntriesLevel', { level })}</span>
              )}
            </div>
          ) : (
            // A table, so a screen reader can move along a line cell by cell and
            // hear which column each one is in. The header row is not drawn.
            <div role="table" aria-label={t('logs.logOutputAriaLabel')}>
              <div role="rowgroup" className="sr-only">
                <div role="row">
                  <span role="columnheader">{t('a11y.settingsAdmin.logColTime')}</span>
                  <span role="columnheader">{t('a11y.settingsAdmin.logColLevel')}</span>
                  <span role="columnheader">{t('a11y.settingsAdmin.logColMessage')}</span>
                </div>
              </div>
              <div role="rowgroup">
                {filtered.map((e, i) => (
                  <LogRow
                    key={`${e.timestamp}-${i}`}
                    entry={e}
                    searchQuery={search}
                    onUserClick={user ? undefined : setUser}
                  />
                ))}
              </div>
            </div>
          )}
        </div>

        {!pinned && (
          <button
            onClick={() => {
              setPinned(true)
              scrollToBottom()
            }}
            aria-label={t('logs.jumpToLatest')}
            style={{
              position: 'absolute',
              bottom: 12,
              right: 12,
              display: 'inline-flex',
              alignItems: 'center',
              gap: 5,
              padding: '5px 12px',
              borderRadius: 20,
              fontSize: 12,
              cursor: 'pointer',
              background: 'var(--bg-card)',
              border: '1px solid var(--border)',
              color: 'var(--text-dim)',
              boxShadow: '0 2px 8px var(--shadow)',
              transition: 'background 0.15s',
            }}
            onMouseEnter={(e) => {
              e.currentTarget.style.background = 'var(--bg-card-hover)'
            }}
            onMouseLeave={(e) => {
              e.currentTarget.style.background = 'var(--bg-card)'
            }}
          >
            <LuArrowDown size={12} aria-hidden="true" />
            {t('logs.jumpToLatest')}
          </button>
        )}
      </div>
    </div>
  )
}
