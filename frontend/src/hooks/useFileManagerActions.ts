import { useCallback, useState, type RefObject } from 'react'
import { useTranslation } from 'react-i18next'
import { files as filesApi, type Schema } from '../api'
import type { ScanStatusHandle } from './useScanStatus'
import {
  EDITOR_TYPES,
  type Flash,
  type LoadedRecord,
  type MarkerPatch,
  type Pane,
  type Side,
  type SplitEdge,
} from '../components/files/fileManagerShared'
import { deletedText, moveResultFlash, renamedPath } from '../components/files/fileManagerHelpers'

type BrowseEntry = Schema<'BrowseEntry'>

interface FileManagerActionsOptions {
  primary: Pane
  secondary: Pane
  split: SplitEdge | null
  paneFor: (side: Side) => Pane
  focusSide: RefObject<Side>
  refreshAll: () => void
  startRescan: ScanStatusHandle['startRescan']
}

/**
 * The file manager's operations on the library, and what they report.
 *
 * Each one calls the API, refreshes the panes it touched, and sets the
 * one-line flash banner with the outcome. The record loads that open the
 * metadata editor and the quick-look preview live here too, along with the
 * record each has open.
 */
export function useFileManagerActions({
  primary,
  secondary,
  split,
  paneFor,
  focusSide,
  refreshAll,
  startRescan,
}: FileManagerActionsOptions) {
  const { t } = useTranslation()
  const [busy, setBusy] = useState(false)
  const [flash, setFlash] = useState<Flash | null>(null)
  const [editing, setEditing] = useState<LoadedRecord | null>(null) // { type, item } for the metadata editor
  // { type, item } for the quick-look preview, once its record has loaded.
  const [previewing, setPreviewing] = useState<LoadedRecord | null>(null)

  const runMove = useCallback(
    async (paths: string[], destination: string) => {
      setBusy(true)
      setFlash(null)
      try {
        const res = await filesApi.move(paths, destination)
        refreshAll()
        setFlash(moveResultFlash(res, t))
      } catch (e) {
        setFlash({ tone: 'error', text: (e as Error).message || t('files.moveFailed') })
      } finally {
        setBusy(false)
      }
    },
    [refreshAll, t]
  )

  const handleCreate = useCallback(
    async (parent: string, name: string, opts?: MarkerPatch) => {
      await filesApi.createFolder(parent, name, opts)
      // Reload the folder it landed in *and* open it, rather than only
      // re-reading what was already on screen: a folder created inside a
      // collapsed parent is otherwise invisible until a manual refresh.
      primary.refreshPath(parent)
      if (split) secondary.refreshPath(parent)
      setFlash({ tone: 'ok', text: t('files.folderCreated', { name }) })
    },
    [primary, secondary, split, t]
  )

  const handleRename = useCallback(
    async (path: string, newName: string) => {
      await filesApi.rename(path, newName)
      // A rename changes the path, which is what the cursor is keyed by, so the
      // old row leaves the tree and the cursor would land on a neighbour. Ask
      // the pane to follow the file to its new path instead: the user renamed
      // *this* file and expects to still be on it (issue #460).
      paneFor(focusSide.current).cursorWhenReady(renamedPath(path, newName))
      refreshAll()
      setFlash({ tone: 'ok', text: t('files.renamed', { name: newName }) })
    },
    [paneFor, focusSide, refreshAll, t]
  )

  // The confirmation, the typed-name guard for a non-empty folder, and the call
  // itself all live in DeleteModal; this only reports what came back. Counts are
  // worth surfacing because a folder delete can take far more with it than the
  // one row that was clicked.
  const handleDeleted = useCallback(
    (res: Schema<'DeleteResponse'>, entry: BrowseEntry) => {
      refreshAll()
      setFlash({ tone: 'ok', text: deletedText(res, entry, t) })
    },
    [refreshAll, t]
  )

  const toggleMarker = useCallback(
    async (entry: BrowseEntry, patch: MarkerPatch) => {
      setBusy(true)
      try {
        await filesApi.setMarkers(entry.path, patch)
        refreshAll()
        setFlash({ tone: 'ok', text: t('files.markersUpdated') })
      } catch (e) {
        setFlash({ tone: 'error', text: (e as Error).message || t('files.markersFailed') })
      } finally {
        setBusy(false)
      }
    },
    [refreshAll, t]
  )

  const scaffold = useCallback(
    async (path: string) => {
      setBusy(true)
      try {
        const res = await filesApi.scaffold(path)
        refreshAll()
        setFlash(
          res.created.length
            ? { tone: 'ok', text: t('files.scaffolded', { count: res.created.length }) }
            : { tone: 'warn', text: t('files.scaffoldNothingToDo') }
        )
      } catch (e) {
        setFlash({ tone: 'error', text: (e as Error).message || t('files.scaffoldFailed') })
      } finally {
        setBusy(false)
      }
    },
    [refreshAll, t]
  )

  /** Re-index just this folder (or file). Scopes are library-relative paths,
   * which is exactly what a browse entry's `path` already is.
   */
  const runRescan = useCallback(
    (scope: string, metadataMode: string) => {
      startRescan({ scope, metadata_mode: metadataMode })
        .then(() => setFlash({ tone: 'ok', text: t('files.rescanStarted', { path: scope }) }))
        .catch((e: Error) =>
          setFlash({ tone: 'error', text: e.message || t('files.rescanFailed') })
        )
    },
    [startRescan, t]
  )

  /** Load the full record behind a row and open the shared metadata editor.
   *
   * The listing carries only what a row renders, so the record is fetched on
   * demand rather than bloating every browse response with fields almost no row
   * will ever need.
   */
  const openMetadata = useCallback(
    async (entry: BrowseEntry) => {
      // The editor is configured per resource type and renders nothing sensible
      // for one it does not know — it read `CONFIG[type].fields` and threw,
      // blanking the page. Refuse up front with a message instead.
      const type = EDITOR_TYPES[entry.collection as string]
      if (!type) {
        setFlash({ tone: 'warn', text: t('files.metadataUnsupported') })
        return
      }
      setBusy(true)
      try {
        const item = await filesApi.record(type, entry.record_id!)
        if (!item?.id) throw new Error(t('files.metadataLoadFailed'))
        setEditing({ type, item })
      } catch (e) {
        setFlash({ tone: 'error', text: (e as Error).message || t('files.metadataLoadFailed') })
      } finally {
        setBusy(false)
      }
    },
    [t]
  )

  /** Load the record behind a row and open the quick-look preview.
   *
   * Same fetch as the metadata editor: the listing carries only what a row
   * renders, and a book preview needs the page count and content token to
   * address its pages at all.
   */
  const openPreview = useCallback(
    async (entry: BrowseEntry) => {
      // `record_id` is checked alongside the type because the keyboard can reach
      // rows the context menu hides: it only offers Preview on an indexed file,
      // while Space lands on whatever the cursor is on. Without this an
      // unindexed file would fetch `record(type, undefined)` and report the
      // fetch failing rather than the honest "nothing to preview".
      const type = EDITOR_TYPES[entry.collection as string]
      if (!type || type === 'system' || !entry.record_id) {
        setFlash({ tone: 'warn', text: t('files.previewUnsupported') })
        return
      }
      setBusy(true)
      try {
        const item = await filesApi.record(type, entry.record_id)
        if (!item?.id) throw new Error(t('files.previewFailed'))
        setPreviewing({ type, item })
      } catch (e) {
        setFlash({ tone: 'error', text: (e as Error).message || t('files.previewFailed') })
      } finally {
        setBusy(false)
      }
    },
    [t]
  )

  return {
    busy,
    flash,
    setFlash,
    editing,
    setEditing,
    previewing,
    setPreviewing,
    runMove,
    handleCreate,
    handleRename,
    handleDeleted,
    toggleMarker,
    scaffold,
    runRescan,
    openMetadata,
    openPreview,
  }
}

export default useFileManagerActions
