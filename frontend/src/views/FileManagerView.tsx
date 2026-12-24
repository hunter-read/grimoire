import { useEffect, useState } from 'react'
import { useTranslation } from 'react-i18next'
import type { Schema } from '../api'
import { useAuth } from '../context/AuthContext'
import FilePane from '../components/files/FilePane'
import NewFolderModal from '../components/files/NewFolderModal'
import RenameModal from '../components/files/RenameModal'
import EntryContextMenu from '../components/files/EntryContextMenu'
import FileManagerHeader from '../components/files/FileManagerHeader'
import UploadPanel from '../components/files/UploadPanel'
import BulkEditModal from '../components/BulkEditModal'
import RescanModal from '../components/RescanModal'
import PreviewModal from '../components/files/PreviewModal'
import DeleteModal from '../components/files/DeleteModal'
import DownloadArchiveModal from '../components/DownloadArchiveModal'
import MoveModal from '../components/files/MoveModal'
import ShortcutsOverlay from '../components/files/ShortcutsOverlay'
import useScanStatus from '../hooks/useScanStatus'
import useFileManagerPanes from '../hooks/useFileManagerPanes'
import useFileManagerActions from '../hooks/useFileManagerActions'
import useFileManagerUploads from '../hooks/useFileManagerUploads'
import type {
  ContextTarget,
  CreateTarget,
  MarkerPatch,
  Pane,
  PaneHandle,
  Side,
} from '../components/files/fileManagerShared'

type BrowseEntry = Schema<'BrowseEntry'>

// The non-standard attributes that turn a file input into a folder picker.
// Spread rather than written inline: React's input typings do not list them.
const FOLDER_PICKER = { webkitdirectory: '', directory: '' }

/**
 * Library file manager (issue #302).
 *
 * Opens as a **single** tree. Two panes are a tool for a specific job — moving
 * things between two distant places — not the default way to look at a library,
 * and forcing a second pane on arrival splits the screen before there is
 * anything to compare. Pinning a folder opens the second pane on the side the
 * user chooses, and closing it returns to one.
 *
 * Everything here is admin-only and mirrors the backend's guarantees: a move
 * relinks the record in place, so tags, favorites, progress, and campaign links
 * survive; the panes show which files are indexed so the stakes of each move are
 * visible.
 */
export default function FileManagerView() {
  const { t } = useTranslation()
  const { user } = useAuth()!
  const isAdmin = user?.role === 'admin'

  const {
    primary,
    secondary,
    paneRefs,
    focusSide,
    paneFor,
    refocusPane,
    split,
    refreshAll,
    pinTo,
    closePane,
  } = useFileManagerPanes()

  const [context, setContext] = useState<ContextTarget | null>(null) // right-click menu
  // { path, allowKinds, allowFrames } for the new-folder modal — the parent and
  // what a folder created there may declare. Carried rather than re-derived: the
  // rules live on the server, and both the row menu and the pane toolbar already
  // have the answer from the browse response.
  const [creatingIn, setCreatingIn] = useState<CreateTarget | null>(null)
  const [renaming, setRenaming] = useState<BrowseEntry | null>(null) // entry
  // The entry pending delete confirmation, and whether its files can go too.
  const [deleting, setDeleting] = useState<{ entry: BrowseEntry; canDeleteFiles: boolean } | null>(
    null
  )
  const [movingEntries, setMovingEntries] = useState<BrowseEntry[] | null>(null) // entries pending a destination
  // Path a context-menu rescan will be scoped to, while its mode modal is open.
  const [rescanning, setRescanning] = useState<string | null>(null)
  // Folder path whose download-format picker is open, or null.
  const [downloading, setDownloading] = useState<BrowseEntry | null>(null)
  const [showShortcuts, setShowShortcuts] = useState(false)
  const { status: scanStatus, startRescan } = useScanStatus()

  useEffect(() => {
    if (!context) return
    const close = () => setContext(null)
    window.addEventListener('click', close)
    window.addEventListener('scroll', close, true)
    return () => {
      window.removeEventListener('click', close)
      window.removeEventListener('scroll', close, true)
    }
  }, [context])

  const {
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
  } = useFileManagerActions({
    primary,
    secondary,
    split,
    paneFor,
    focusSide,
    refreshAll,
    startRescan,
  })

  const {
    uploadTarget,
    fileInput,
    folderInput,
    showUploads,
    setShowUploads,
    uploads,
    startUpload,
    pickFiles,
    handleExternalDrop,
  } = useFileManagerUploads(refreshAll)

  // Move the selection into the other pane's folder — the fallback for a
  // selection too large to drag comfortably.
  const sendAcross = (from: Pane, to: Pane) => {
    if (!from.selected.size) return
    // runMove and the handlers below report their own failures in the flash bar.
    void runMove([...from.selected], to.path)
  }

  if (!isAdmin) {
    return (
      <div style={{ padding: 40, textAlign: 'center', color: 'var(--text-dim)' }}>
        {t('files.adminOnly')}
      </div>
    )
  }

  // Singleton container kinds another folder already claims, which the row
  // menu leaves out of its container-kind submenu.
  const takenSingletons = primary.singletonsTaken || {}

  // Erasing a folder takes write access inside it too, for whatever it holds.
  const askDelete = (entry: BrowseEntry, pane: Pane) =>
    setDeleting({
      entry,
      canDeleteFiles: pane.canChange(entry.path) && !(entry.is_dir && entry.writable === false),
    })

  // Whether the right-clicked row can be moved or renamed.
  const contextCanChange = !!context && paneFor(context.side).canChange(context.entry.path)

  const stacked = split === 'top' || split === 'bottom'
  // The second pane comes first in DOM order for 'left' and 'top' so the pinned
  // folder actually appears on that side.
  const secondFirst = split === 'left' || split === 'top'

  const renderPane = (pane: Pane, side: Side) => (
    <FilePane
      key={side}
      ref={(handle: PaneHandle | null) => {
        paneRefs.current[side] = handle
      }}
      pane={pane}
      side={side}
      // runMove and scaffold report their own failures in the flash bar.
      onDropPaths={(paths: string[], destination: string) => void runMove(paths, destination)}
      onDropFiles={handleExternalDrop}
      onOpenContext={(payload: ContextTarget) => {
        focusSide.current = payload.side
        setContext(payload)
      }}
      onNewFolder={(path: string) =>
        setCreatingIn({
          path,
          allowKinds: pane.childrenAcceptContainerKind,
          allowFrames: pane.childrenAcceptFramesMarker,
        })
      }
      // Upload and category scaffolding act on the folder the pane is showing,
      // so they live in its toolbar rather than in the row menu.
      onPickFiles={pickFiles}
      onScaffold={(path: string) => void scaffold(path)}
      // The keyboard equivalents of the context menu's entries. The pane knows
      // which row the cursor is on; what to do with it lives here, beside the
      // state each one opens. Each records the pane it came from, so closing
      // the dialog returns the keys to the tree the user was driving.
      onPreview={(entry: BrowseEntry) => {
        focusSide.current = side
        void openPreview(entry)
      }}
      onRename={(entry: BrowseEntry) => {
        if (entry.linked) return setFlash({ tone: 'warn', text: t('files.linkedReadOnly') })
        if (!pane.canChange(entry.path)) {
          return setFlash({ tone: 'warn', text: t('files.readOnlyHint') })
        }
        focusSide.current = side
        setRenaming(entry)
      }}
      onDelete={(entry: BrowseEntry) => {
        focusSide.current = side
        askDelete(entry, pane)
      }}
      onOpenMetadata={(entry: BrowseEntry) => {
        focusSide.current = side
        void openMetadata(entry)
      }}
      onShowShortcuts={() => setShowShortcuts(true)}
      // Both panes are closable once split: the user may want to keep either
      // one, and only offering it on the second forces a re-pin to get there.
      onClose={split ? () => closePane(side) : undefined}
      // Each pane owns its own scroll region, so one tree never drags the
      // other — or the page — along with it.
      fill
    />
  )

  const panes = split
    ? secondFirst
      ? [renderPane(secondary, 'secondary'), renderPane(primary, 'primary')]
      : [renderPane(primary, 'primary'), renderPane(secondary, 'secondary')]
    : [renderPane(primary, 'primary')]

  return (
    // A fixed-height column: the page itself never scrolls, so the trees keep
    // their own scrollbars and the toolbar stays put.
    // Claims whatever vertical space the shell has left and never scrolls
    // itself, so the trees inside divide that space and scroll independently —
    // the same however the split is oriented.
    <div
      style={{
        padding: '16px 24px 20px',
        maxWidth: 1600,
        width: '100%',
        margin: '0 auto',
        flex: '1 1 0',
        display: 'flex',
        flexDirection: 'column',
        minHeight: 0,
        boxSizing: 'border-box',
      }}
    >
      <FileManagerHeader
        primary={primary}
        secondary={secondary}
        split={split}
        busy={busy}
        flash={flash}
        sendAcross={sendAcross}
        refreshAll={refreshAll}
        onShowShortcuts={() => setShowShortcuts(true)}
      />

      {showUploads && <UploadPanel queue={uploads} onClose={() => setShowUploads(false)} />}

      {/* One input for files, one for folders: `webkitdirectory` is what makes
          the browser report each file's path within the picked folder, and it
          cannot be toggled on a single input reliably across browsers. */}
      <input
        ref={fileInput}
        type="file"
        multiple
        data-testid="file-input"
        style={{ display: 'none' }}
        onChange={(e) => startUpload(e.target.files, uploadTarget.current)}
      />
      <input
        ref={folderInput}
        type="file"
        multiple
        {...FOLDER_PICKER}
        data-testid="folder-input"
        style={{ display: 'none' }}
        onChange={(e) => startUpload(e.target.files, uploadTarget.current)}
      />

      <div
        style={{
          flex: 1,
          minHeight: 0,
          display: 'flex',
          flexDirection: stacked ? 'column' : 'row',
          gap: 12,
        }}
        data-testid={`split-${split || 'none'}`}
      >
        {panes}
      </div>

      <p
        style={{
          fontSize: 12,
          color: 'var(--text-muted)',
          margin: '10px 0 0',
          lineHeight: 1.6,
          flexShrink: 0,
        }}
      >
        {t('files.dragHint')}
      </p>

      {context && (
        <EntryContextMenu
          context={context}
          canMove={contextCanChange}
          split={split}
          scanRunning={scanStatus.running}
          takenSingletons={takenSingletons}
          onClose={() => setContext(null)}
          onPreview={openPreview}
          onEditMetadata={openMetadata}
          onRescan={setRescanning}
          onDownload={setDownloading}
          onNewFolder={setCreatingIn}
          onPickFiles={pickFiles}
          onScaffold={scaffold}
          onPin={pinTo}
          onToggleMarker={toggleMarker}
          onMove={setMovingEntries}
          onRename={setRenaming}
          onDelete={(entry: BrowseEntry) => askDelete(entry, paneFor(context.side))}
        />
      )}

      {creatingIn !== null && (
        <NewFolderModal
          parent={creatingIn.path}
          allowKinds={creatingIn.allowKinds}
          allowFrames={creatingIn.allowFrames}
          onClose={() => setCreatingIn(null)}
          onCreate={(name: string, opts?: MarkerPatch) => handleCreate(creatingIn.path, name, opts)}
        />
      )}

      {renaming && (
        <RenameModal
          entry={renaming}
          onClose={() => {
            setRenaming(null)
            refocusPane()
          }}
          onRename={handleRename}
        />
      )}

      {downloading && (
        <DownloadArchiveModal
          title={downloading.path}
          params={{ type: 'library_folder', folder: downloading.path }}
          onClose={() => setDownloading(null)}
        />
      )}

      {deleting && (
        <DeleteModal
          entry={deleting.entry}
          canDeleteFiles={deleting.canDeleteFiles}
          onClose={() => {
            setDeleting(null)
            refocusPane()
          }}
          onDeleted={handleDeleted}
        />
      )}

      {movingEntries && (
        <MoveModal
          items={movingEntries}
          onClose={() => setMovingEntries(null)}
          onMoved={(res: Schema<'MoveResponse'>) => {
            refreshAll()
            setFlash({ tone: 'ok', text: t('files.movedCount', { count: res.count }) })
          }}
        />
      )}

      {previewing && (
        <PreviewModal
          type={previewing.type}
          item={previewing.item}
          onClose={() => {
            setPreviewing(null)
            refocusPane()
          }}
        />
      )}

      {showShortcuts && <ShortcutsOverlay onClose={() => setShowShortcuts(false)} />}

      {rescanning !== null && (
        <RescanModal
          scope={rescanning}
          onConfirm={(mode: string) => runRescan(rescanning, mode)}
          onClose={() => setRescanning(null)}
        />
      )}

      {editing && (
        <BulkEditModal
          type={editing.type}
          items={[editing.item]}
          onClose={() => {
            setEditing(null)
            refocusPane()
          }}
          onSaved={() => {
            setEditing(null)
            // Saving closes the editor by its own route rather than through
            // `onClose`, so it has to hand the keys back too — and this is the
            // common way out of the dialog, not the exception.
            refocusPane()
            refreshAll()
            setFlash({ tone: 'ok', text: t('files.metadataSaved') })
          }}
        />
      )}
    </div>
  )
}
