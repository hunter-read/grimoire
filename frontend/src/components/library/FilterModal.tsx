import { useState, type CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { LuX, LuSearch } from 'react-icons/lu'
import MultiSelectDropdown from '../metadata/MultiSelectDropdown'
import TagQueryEditor from './TagQueryEditor'
import { FILTER_NONE, FILTER_ANY } from './specialFilters'
import { isEmptyQuery } from './tagQuery'

/** One choice in a select, multi-select or tag filter. */
export interface FilterOption {
  value: string
  label: string
}

/** A single-select filter (`<select>`), with the presence options unless `special` is false. */
export interface SelectFilterDef {
  key: string
  label: string
  allLabel?: string
  options: FilterOption[]
  special?: boolean
}

/** A multi-select filter, with the presence options unless `special` is false. */
export interface MultiFilterDef {
  key: string
  label: string
  options: FilterOption[]
  emptyLabel?: string
  searchPlaceholder?: string
  special?: boolean
}

/** A grouped AND/OR tag filter (see ./tagQuery). */
export interface QueryFilterDef {
  key: string
  label: string
  options: FilterOption[]
  emptyLabel?: string
  searchPlaceholder?: string
}

/** A checkbox (`boolean`) or a tri-state any/true/false select. */
export interface ToggleFilterDef {
  key: string
  label: string
  boolean?: boolean
  anyLabel?: string
  trueLabel?: string
  falseLabel?: string
}

/** The filter values, keyed by each definition's `key`. */
export interface Filters {
  search?: string
  [key: string]: unknown
}

/** A gallery's sort + filter state. A type alias so a saved preset's state casts to it. */
export type SortFilterState = {
  sort: string
  order: string
  filters?: Filters
}

/** Save the current state as a named preset. */
export type SavePreset = (name: string, opts: { asDefault: boolean }) => void

export interface FilterModalProps {
  state: SortFilterState
  onChange: (next: SortFilterState) => void
  selectFilters?: SelectFilterDef[]
  multiFilters?: MultiFilterDef[]
  queryFilters?: QueryFilterDef[]
  toggleFilters?: ToggleFilterDef[]
  showSearch?: boolean
  searchPlaceholder?: string
  onSavePreset?: SavePreset
  onClose: () => void
}

/**
 * Modal housing all filter controls for a scope, plus a "save as filter"
 * section so a preset can be created right from here. Filter definitions are
 * passed in; the modal edits `state.filters` via `onChange` and can create a
 * saved preset via `onSavePreset`.
 *
 * Props:
 *  - state, onChange: the sort/filter state and its setter
 *  - selectFilters, multiFilters, queryFilters, toggleFilters: same shapes as
 *    the toolbar; `queryFilters` render the grouped AND/OR tag builder
 *  - onSavePreset(name, { asDefault }): create a preset from the current state
 *  - onClose()
 */
export default function FilterModal({
  state,
  onChange,
  selectFilters = [],
  multiFilters = [],
  queryFilters = [],
  toggleFilters = [],
  showSearch = true,
  searchPlaceholder,
  onSavePreset,
  onClose,
}: FilterModalProps) {
  const { t } = useTranslation()
  const [saveName, setSaveName] = useState('')
  const [saveAsDefault, setSaveAsDefault] = useState(false)

  const filters = state.filters || {}
  const setFilter = (key: string, value: unknown) =>
    onChange({ ...state, filters: { ...filters, [key]: value } })

  const isActive = (v: unknown) => {
    if (v === undefined || v === null || v === '' || v === 'any') return false
    // A grouped tag filter is an array of groups; an all-empty one is inactive.
    if (Array.isArray(v)) return v.length > 0 && !isEmptyQuery(v)
    return true
  }
  const activeCount = Object.values(filters).filter(isActive).length

  const clearFilters = () => onChange({ ...state, filters: {} })

  const submitSave = () => {
    const name = saveName.trim()
    if (!name) return
    onSavePreset?.(name, { asDefault: saveAsDefault })
    setSaveName('')
    setSaveAsDefault(false)
    onClose()
  }

  // Boolean toggles (e.g. "Favorites only") always render first; other toggle
  // filters (tri-state selects like Explicit) render after the select/multi
  // filters in their configured order.
  const booleanToggles = toggleFilters.filter((f) => f.boolean)
  const otherToggles = toggleFilters.filter((f) => !f.boolean)

  const renderToggle = (f: ToggleFilterDef) =>
    f.boolean ? (
      <label
        key={f.key}
        style={{ display: 'flex', alignItems: 'center', gap: 10, cursor: 'pointer' }}
      >
        <input
          type="checkbox"
          checked={filters[f.key] === true}
          onChange={(e) => setFilter(f.key, e.target.checked ? true : undefined)}
          style={{ width: 15, height: 15, accentColor: 'var(--gold)' }}
        />
        <span style={{ fontSize: 14, color: 'var(--text-dim)' }}>{f.label}</span>
      </label>
    ) : (
      <div key={f.key}>
        <label style={label}>{f.label}</label>
        <select
          aria-label={f.label}
          value={filters[f.key] === undefined ? 'any' : String(filters[f.key])}
          onChange={(e) =>
            setFilter(f.key, e.target.value === 'any' ? undefined : e.target.value === 'true')
          }
          style={control}
        >
          <option value="any">{f.anyLabel || t('sortFilter.explicitAny')}</option>
          <option value="true">{f.trueLabel || t('sortFilter.filterExplicit')}</option>
          <option value="false">{f.falseLabel || t('sortFilter.filterHideExplicit')}</option>
        </select>
      </div>
    )

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label={t('sortFilter.filters')}
      style={overlay}
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div style={panel}>
        <div style={header}>
          <span style={{ fontSize: 15, fontWeight: 600 }}>{t('sortFilter.filters')}</span>
          <button onClick={onClose} style={closeBtn} aria-label={t('common.close')}>
            <LuX size={16} />
          </button>
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {/* Favorites (and any other boolean toggles) are always the first
              filter option. */}
          {booleanToggles.map(renderToggle)}

          {/* Title search box (all categories). */}
          {showSearch && (
            <div>
              <label style={label}>{t('sortFilter.searchLabel')}</label>
              <div style={{ position: 'relative' }}>
                <LuSearch
                  size={13}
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
                  type="text"
                  aria-label={t('sortFilter.searchLabel')}
                  value={filters.search || ''}
                  onChange={(e) => setFilter('search', e.target.value || undefined)}
                  placeholder={searchPlaceholder || t('sortFilter.searchPlaceholder')}
                  style={{ ...control, paddingLeft: 28 }}
                />
              </div>
            </div>
          )}

          {selectFilters.map((f) => (
            <div key={f.key}>
              <label style={label}>{f.label}</label>
              <select
                aria-label={f.label}
                value={(filters[f.key] as string | undefined) || ''}
                onChange={(e) => setFilter(f.key, e.target.value || undefined)}
                style={control}
              >
                <option value="">{f.allLabel}</option>
                {/* Presence filters sit at the very top, separated from the
                    concrete values below them. */}
                {f.special !== false && (
                  <optgroup label={t('sortFilter.specialGroup')}>
                    <option value={FILTER_NONE}>
                      {t('sortFilter.specialNone', { field: f.label })}
                    </option>
                    <option value={FILTER_ANY}>
                      {t('sortFilter.specialAny', { field: f.label })}
                    </option>
                  </optgroup>
                )}
                {f.options.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </div>
          ))}

          {multiFilters.map((f) => (
            <div key={f.key}>
              <label style={label}>{f.label}</label>
              <MultiSelectDropdown
                label={f.label}
                options={f.options}
                selected={Array.isArray(filters[f.key]) ? (filters[f.key] as string[]) : []}
                onChange={(next: string[]) => setFilter(f.key, next.length ? next : undefined)}
                emptyLabel={f.emptyLabel}
                searchPlaceholder={f.searchPlaceholder}
                specialOptions={
                  f.special === false
                    ? []
                    : [
                        {
                          value: FILTER_NONE,
                          label: t('sortFilter.specialNone', { field: f.label }),
                        },
                        {
                          value: FILTER_ANY,
                          label: t('sortFilter.specialAny', { field: f.label }),
                        },
                      ]
                }
              />
            </div>
          ))}

          {queryFilters.map((f) => (
            <div key={f.key}>
              <label style={label}>{f.label}</label>
              <TagQueryEditor
                value={filters[f.key]}
                onChange={(next) => setFilter(f.key, next)}
                options={f.options}
                label={f.label}
                emptyLabel={f.emptyLabel}
                searchPlaceholder={f.searchPlaceholder}
              />
            </div>
          ))}

          {otherToggles.map(renderToggle)}
        </div>

        {/* Save-as-filter section. */}
        <div style={{ borderTop: '1px solid var(--border)', marginTop: 16, paddingTop: 14 }}>
          <label style={label}>{t('sortFilter.saveCurrent')}</label>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
            <input
              type="text"
              value={saveName}
              onChange={(e) => setSaveName(e.target.value)}
              maxLength={120}
              onKeyDown={(e) => e.key === 'Enter' && submitSave()}
              placeholder={t('sortFilter.savePrompt')}
              aria-label={t('sortFilter.savePrompt')}
              style={{ ...control, flex: '1 1 160px' }}
            />
            <label
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 6,
                fontSize: 12,
                color: 'var(--text-dim)',
                cursor: 'pointer',
              }}
            >
              <input
                type="checkbox"
                checked={saveAsDefault}
                onChange={(e) => setSaveAsDefault(e.target.checked)}
                style={{ accentColor: 'var(--gold)' }}
              />
              {t('sortFilter.saveAsDefault')}
            </label>
            <button
              type="button"
              onClick={submitSave}
              disabled={!saveName.trim()}
              style={{
                ...control,
                cursor: saveName.trim() ? 'pointer' : 'not-allowed',
                color: 'var(--gold)',
                opacity: saveName.trim() ? 1 : 0.5,
              }}
            >
              {t('common.save')}
            </button>
          </div>
        </div>

        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            marginTop: 16,
          }}
        >
          <button
            type="button"
            onClick={clearFilters}
            disabled={activeCount === 0}
            style={{
              ...control,
              cursor: activeCount ? 'pointer' : 'not-allowed',
              color: 'var(--text-muted)',
              opacity: activeCount ? 1 : 0.5,
            }}
          >
            {t('sortFilter.clear')}
          </button>
          <button
            type="button"
            onClick={onClose}
            style={{
              ...control,
              cursor: 'pointer',
              background: 'var(--gold-dim)',
              color: 'var(--bg-deep)',
              fontWeight: 600,
            }}
          >
            {t('common.done')}
          </button>
        </div>
      </div>
    </div>
  )
}

const overlay: CSSProperties = {
  position: 'fixed',
  inset: 0,
  background: 'var(--overlay)',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  zIndex: 100,
  padding: 16,
}
const panel: CSSProperties = {
  background: 'var(--bg-panel)',
  border: '1px solid var(--border)',
  borderRadius: 12,
  padding: 20,
  width: '100%',
  maxWidth: 460,
  maxHeight: '85vh',
  overflowY: 'auto',
}
const header: CSSProperties = {
  display: 'flex',
  justifyContent: 'space-between',
  alignItems: 'center',
  marginBottom: 16,
}
const closeBtn: CSSProperties = {
  background: 'none',
  border: 'none',
  cursor: 'pointer',
  color: 'var(--text-muted)',
  display: 'flex',
}
const label: CSSProperties = {
  display: 'block',
  fontSize: 12,
  color: 'var(--text-muted)',
  fontWeight: 500,
  marginBottom: 6,
}
const control: CSSProperties = {
  fontSize: 13,
  padding: '6px 10px',
  borderRadius: 6,
  background: 'var(--bg-input)',
  border: '1px solid var(--border-control)',
  color: 'var(--text)',
  width: '100%',
  boxSizing: 'border-box',
}
