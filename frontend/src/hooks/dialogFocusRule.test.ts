import { describe, it, expect } from 'vitest'

/**
 * A component that renders `role="dialog"` uses `useDialogFocus`.
 *
 * The hook is what moves focus into a modal, keeps Tab inside it, closes only
 * the dialog holding focus on Escape, and hands focus back to what opened it.
 * A dialog that rolls its own usually gets one of those wrong - a window-wide
 * Escape listener closes every dialog in a stack at once - so a new one must
 * use the hook.
 *
 * The files below predate the rule. Each is a debt, not a precedent: move it
 * onto the hook and take it off the list (the second test fails until you do).
 */
const NOT_YET = new Set([
  'components/AddToCampaignModal.tsx',
  'components/BulkEditModal.tsx',
  'components/DownloadArchiveModal.tsx',
  'components/RescanModal.tsx',
  'components/StatsModal.tsx',
  'components/characters/AllValuesDialog.tsx',
  'components/characters/ContentBrowser.tsx',
  'components/characters/PackCatalogue.tsx',
  'components/characters/RulesetEntryDialog.tsx',
  'components/characters/SheetCatalogue.tsx',
  'components/files/DeleteModal.tsx',
  'components/files/MoveModal.tsx',
  'components/files/NewFolderModal.tsx',
  'components/files/PreviewModal.tsx',
  'components/files/RenameModal.tsx',
  'components/files/ShortcutsOverlay.tsx',
  'components/library/FilterModal.tsx',
  'components/maps/vtt/SendVttToCampaignDialog.tsx',
  'components/reader/BookmarkDialog.tsx',
  'components/reader/ReaderToolbar.tsx',
  'components/search/SearchHelp.tsx',
  'components/share/ShareLinkDialog.tsx',
  'components/system/ApplyToAllDialog.tsx',
  'components/system/BookDetailsModal.tsx',
  'components/system/MetadataFetchDialog.tsx',
  'components/tokens/editor/SendToCampaignDialog.tsx',
])

const sources = import.meta.glob<string>(['../**/*.tsx', '!../**/*.test.tsx'], {
  query: '?raw',
  import: 'default',
  eager: true,
})

// `role="dialog"` (or `role={'dialog'}`) as a JSX attribute. A selector such as
// `'[role="dialog"]'`, which only looks for an open dialog, is not one.
const RENDERS_DIALOG = /(?<!\[)\brole=(?:"dialog"|\{\s*['"]dialog['"]\s*\})/

function rendersDialog(source: string): boolean {
  return RENDERS_DIALOG.test(source)
}

const dialogs = Object.entries(sources)
  .filter(([, source]) => rendersDialog(source))
  .map(([path, source]) => ({ path: path.replace(/^\.\.\//, ''), source }))

describe('every dialog uses useDialogFocus', () => {
  it('finds the dialogs', () => {
    expect(dialogs.length).toBeGreaterThan(30)
  })

  it('no dialog outside the list skips the hook', () => {
    const missing = dialogs
      .filter(({ path, source }) => !NOT_YET.has(path) && !source.includes('useDialogFocus('))
      .map(({ path }) => path)
    expect(missing).toEqual([])
  })

  it('the list only holds dialogs that still skip it', () => {
    const byPath = new Map(dialogs.map(({ path, source }) => [path, source]))
    const stale = [...NOT_YET].filter((path) => {
      const source = byPath.get(path)
      return source === undefined || source.includes('useDialogFocus(')
    })
    expect(stale).toEqual([])
  })

  it('tells a rendered dialog from a selector looking for one', () => {
    expect(rendersDialog('<div role="dialog" aria-modal="true">')).toBe(true)
    expect(rendersDialog("<div role={'dialog'}>")).toBe(true)
    expect(rendersDialog(`document.querySelector('[role="dialog"]')`)).toBe(false)
    expect(rendersDialog('<div role="dialogue">')).toBe(false)
  })
})
