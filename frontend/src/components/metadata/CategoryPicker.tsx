import { useState, useRef, useEffect, type KeyboardEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { slugify } from '../../constants'

/**
 * Single-value combobox for a book category, matching the GenrePicker feel: one
 * input that filters the known options as you type (shown by their friendly
 * label), lets you pick one, or create a brand-new custom category. The stored
 * value is always a slug; `options` is `[{ value: slug, label }]`.
 */
export interface CategoryOption {
  value: string
  label: string
}

export interface CategoryPickerProps {
  /** The stored category slug. */
  value: string
  onChange: (slug: string) => void
  options: CategoryOption[]
  /** The input's accessible name, where the page holds more than one picker. */
  ariaLabel?: string
}

type CategoryRow = CategoryOption & { type: 'option' | 'create' }

export default function CategoryPicker({
  value,
  onChange,
  options,
  ariaLabel,
}: CategoryPickerProps) {
  const { t } = useTranslation()
  const [query, setQuery] = useState('')
  const [editing, setEditing] = useState(false)
  const [open, setOpen] = useState(false)
  // The highlighted row. Null follows the current value, until arrows, typing or
  // the pointer pick another: options can arrive after focus, which would move
  // a fixed index onto another row and let Enter commit that.
  const [activeIdx, setActiveIdx] = useState<number | null>(0)
  const wrapRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<HTMLInputElement>(null)
  // Where the pointer last was over the list: a row only takes the highlight
  // when the pointer moves onto it, not when a keyboard scroll slides it under
  // a pointer at rest.
  const pointer = useRef<{ x: number; y: number } | null>(null)

  const labelFor = (slug: string) => options.find((o) => o.value === slug)?.label || slug

  useEffect(() => {
    const onDoc = (e: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) {
        setOpen(false)
        setEditing(false)
        setQuery('')
      }
    }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [])

  const q = query.trim().toLowerCase()
  // An option with an empty value is a reset ("its own category"): offered
  // before anything is typed, never as a match for what is.
  const matches = options.filter((o) =>
    q ? o.value && (o.label.toLowerCase().includes(q) || o.value.toLowerCase().includes(q)) : true
  )
  const slugQ = slugify(query)
  const exists = options.some((o) => o.value === slugQ)
  const canCreate = slugQ.length > 0 && !exists

  const rows: CategoryRow[] = [
    ...matches.map((o) => ({ type: 'option' as const, ...o })),
    ...(canCreate ? [{ type: 'create' as const, value: slugQ, label: query.trim() }] : []),
  ]
  const active =
    activeIdx ??
    Math.max(
      0,
      rows.findIndex((r) => r.value === value)
    )

  const openList = () => {
    setEditing(true)
    setQuery('')
    setOpen(true)
    // On the current value, so Enter before typing anything keeps it.
    setActiveIdx(null)
  }

  const commit = (row: CategoryRow | undefined) => {
    if (!row) return
    onChange(row.value)
    setEditing(false)
    setOpen(false)
    setQuery('')
    setActiveIdx(null)
  }

  // Focus stays in the input after a pick (or Escape), so the label it shows
  // is selected whenever it is drawn: typing next replaces it rather than
  // adding to it. Keyed on the label, as a parent may apply the pick later.
  const shown = labelFor(value)
  useEffect(() => {
    if (!editing && document.activeElement === inputRef.current) inputRef.current?.select()
  }, [editing, shown])

  // Keep the highlighted row in view: it starts on the current value, which
  // can sit below the list's fold.
  const listRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const row = listRef.current?.querySelector<HTMLElement>('[aria-selected="true"]')
    row?.scrollIntoView?.({ block: 'nearest' })
  }, [open, active])

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault()
      // A closed list opens on the current value, as Enter opens it.
      if (!open) openList()
      else setActiveIdx(Math.min(active + 1, rows.length - 1))
    } else if (e.key === 'ArrowUp') {
      e.preventDefault()
      setActiveIdx(Math.max(active - 1, 0))
    } else if (e.key === 'Enter') {
      e.preventDefault()
      // With the list closed there is no row to pick: Enter opens it instead.
      if (open) commit(rows[active] || rows[0])
      else openList()
    } else if (e.key === 'Escape') {
      setEditing(false)
      setOpen(false)
      setQuery('')
      setActiveIdx(null)
    }
  }

  return (
    <div
      ref={wrapRef}
      style={{ position: 'relative' }}
      onBlur={(e) => {
        // Tabbing away closes it, as a click outside does.
        if (!wrapRef.current?.contains(e.relatedTarget as Node | null)) {
          setOpen(false)
          setEditing(false)
          setQuery('')
        }
      }}
    >
      <input
        ref={inputRef}
        type="text"
        role="combobox"
        aria-expanded={open}
        aria-label={ariaLabel || t('bookEditor.categoryLabel')}
        value={editing ? query : labelFor(value)}
        onFocus={openList}
        // A pick leaves focus in the input, so a click must reopen it too.
        onClick={() => {
          if (!open) openList()
        }}
        onChange={(e) => {
          setEditing(true)
          setQuery(e.target.value)
          setOpen(true)
          setActiveIdx(0)
        }}
        onKeyDown={onKeyDown}
        placeholder={t('bookEditor.categoryPlaceholder')}
        style={{ width: '100%', fontSize: 13 }}
      />
      {open && rows.length > 0 && (
        <div
          ref={listRef}
          role="listbox"
          // Keeps focus in the input, so the blur above never closes the list
          // before a click on a row (or its scrollbar) lands.
          onMouseDown={(e) => e.preventDefault()}
          style={{
            position: 'absolute',
            left: 0,
            right: 0,
            top: '100%',
            zIndex: 30,
            marginTop: 2,
            maxHeight: 240,
            overflowY: 'auto',
            background: 'var(--bg-card)',
            border: '1px solid var(--border)',
            borderRadius: 8,
            boxShadow: '0 6px 20px var(--shadow)',
          }}
        >
          {rows.map((row, i) => (
            <button
              key={row.type === 'create' ? '__create__' : row.value}
              type="button"
              role="option"
              aria-selected={i === active}
              // Out of the tab order: Tab leaves the picker, arrows move here.
              tabIndex={-1}
              onMouseMove={(e) => {
                const last = pointer.current
                pointer.current = { x: e.clientX, y: e.clientY }
                if (last && last.x === e.clientX && last.y === e.clientY) return
                setActiveIdx(i)
              }}
              onClick={() => commit(row)}
              style={{
                width: '100%',
                textAlign: 'left',
                fontSize: 13,
                padding: '6px 10px',
                background: i === active ? 'var(--bg-card-hover)' : 'none',
                border: 'none',
                cursor: 'pointer',
                color: row.type === 'create' ? 'var(--gold)' : 'var(--text)',
                display: 'block',
              }}
            >
              {row.type === 'create'
                ? t('bookEditor.createCategory', { name: row.label })
                : row.label}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}
