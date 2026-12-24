import type { MouseEvent } from 'react'
import { useTranslation } from 'react-i18next'
import {
  LuBoxes,
  LuDownload,
  LuEye,
  LuFolderInput,
  LuFolderPlus,
  LuFolderUp,
  LuFrame,
  LuLayoutGrid,
  LuPanelRight,
  LuPencil,
  LuRefreshCw,
  LuTags,
  LuTrash2,
  LuUpload,
} from 'react-icons/lu'
import type { Schema } from '../../api'
import ContextMenu from './ContextMenu'
import LinkedNote from './LinkedNote'
import MenuSubmenu from './MenuSubmenu'
import {
  SPLIT_ICONS,
  menuHover,
  menuItem,
  type ContextTarget,
  type CreateTarget,
  type MarkerPatch,
  type SplitEdge,
} from './fileManagerShared'
import { availableKinds } from './fileManagerHelpers'

type BrowseEntry = Schema<'BrowseEntry'>

export interface EntryContextMenuProps {
  /** The row that was right-clicked, and where. */
  context: ContextTarget
  /** Whether the folder holding the row can be written: move and rename need it. */
  canMove: boolean
  /** The edge the second pane is pinned to, or null with one pane open. */
  split: SplitEdge | null
  /** Whether a library scan is running, which disables a scoped rescan. */
  scanRunning: boolean
  /** Singleton container kinds already claimed, by kind. */
  takenSingletons: Record<string, unknown>
  /** Close the menu; every entry calls this after acting. */
  onClose: () => void
  onPreview: (entry: BrowseEntry) => Promise<void>
  onEditMetadata: (entry: BrowseEntry) => Promise<void>
  onRescan: (path: string) => void
  onDownload: (entry: BrowseEntry) => void
  onNewFolder: (target: CreateTarget) => void
  onPickFiles: (destination: string, kind: 'files' | 'folder') => void
  onScaffold: (path: string) => Promise<void>
  onPin: (folderPath: string, edge: SplitEdge) => void
  onToggleMarker: (entry: BrowseEntry, patch: MarkerPatch) => Promise<void>
  onMove: (entries: BrowseEntry[]) => void
  onRename: (entry: BrowseEntry) => void
  onDelete: (entry: BrowseEntry) => void
}

/**
 * The file manager's right-click menu for one row: preview, metadata, rescan,
 * the folder-only actions (download, new folder, uploads, scaffolding, pinning
 * and markers), then move / rename / delete.
 */
export default function EntryContextMenu({
  context,
  canMove,
  split,
  scanRunning,
  takenSingletons,
  onClose,
  onPreview,
  onEditMetadata,
  onRescan,
  onDownload,
  onNewFolder,
  onPickFiles,
  onScaffold,
  onPin,
  onToggleMarker,
  onMove,
  onRename,
  onDelete,
}: EntryContextMenuProps) {
  const { t } = useTranslation()
  // Grimoire reads through a symbolic link and never writes through one (issue
  // #978), so a linked row's menu offers nothing that changes the disk.
  const contextLinked = !!context.entry.linked
  // The same goes for a folder on a read-only mount. Asked of the folder itself,
  // where `canMove` is about the one holding it: either may be the mount.
  const canWriteInside = !contextLinked && context.entry.writable !== false

  return (
    <ContextMenu
      key={`${context.x},${context.y}`}
      x={context.x}
      y={context.y}
      onClick={(e: MouseEvent) => e.stopPropagation()}
      onClose={onClose}
    >
      {/* Only indexed *files* can be previewed — a system folder has a
          record but nothing to show. */}
      {context.entry.record_id && !context.entry.is_dir && (
        <button
          style={menuItem}
          {...menuHover}
          data-testid="preview-entry"
          onClick={() => {
            void onPreview(context.entry)
            onClose()
          }}
        >
          <LuEye size={13} /> {t('files.preview')}
        </button>
      )}

      {/* Anything Grimoire has a record for — an indexed file, or a system
          folder — carries editable metadata. The same editor the item pages
          use is reused here rather than a second, diverging form. */}
      {context.entry.record_id && context.entry.collection && (
        <button
          style={menuItem}
          {...menuHover}
          data-testid="edit-metadata"
          onClick={() => {
            void onEditMetadata(context.entry)
            onClose()
          }}
        >
          <LuTags size={13} /> {t('files.editMetadata')}
        </button>
      )}

      {/* Scoped rescan. Offered for files as well as folders: the scope is a
          path either way, and re-indexing the one book you just replaced
          beats re-walking the whole library. Disabled while a scan runs,
          since the backend takes one at a time. */}
      <button
        style={{ ...menuItem, opacity: scanRunning ? 0.5 : 1 }}
        {...menuHover}
        disabled={scanRunning}
        data-testid="rescan-entry"
        onClick={() => {
          onRescan(context.entry.path)
          onClose()
        }}
      >
        <LuRefreshCw size={13} /> {t('files.rescanHere')}
      </button>

      {context.entry.is_dir && (
        <>
          {/* Downloads the folder *as it sits on disk* — every file under
              it, indexed or not — rather than the subset Grimoire has rows
              for. That is the whole point of asking for it from the file
              manager, which browses the filesystem rather than the index. */}
          <button
            style={menuItem}
            {...menuHover}
            data-testid="download-folder"
            onClick={() => {
              onDownload(context.entry)
              onClose()
            }}
          >
            <LuDownload size={13} /> {t('files.downloadFolder')}
          </button>

          {/* Creating a folder is a property of the place you clicked, so it
              belongs here rather than in a toolbar that has no idea which
              folder you meant. Not in a folder Grimoire only reads - a linked
              one (issue #978) or a read-only mount - and nor is anything else
              that writes. */}
          {canWriteInside && (
            <>
              <button
                style={menuItem}
                {...menuHover}
                onClick={() => {
                  // A folder created *inside* this row is one level deeper, so
                  // it inherits what this row's own children may declare: a
                  // child of a books/ container is a system slot, a child of a
                  // system folder is a category and may not be a container.
                  onNewFolder({
                    path: context.entry.path,
                    allowKinds: !!context.entry.category_host,
                    allowFrames: !!context.entry.accepts_frames_marker,
                  })
                  onClose()
                }}
              >
                <LuFolderPlus size={13} /> {t('files.newFolderInside')}
              </button>

              <button
                style={menuItem}
                {...menuHover}
                data-testid="upload-files"
                onClick={() => {
                  onPickFiles(context.entry.path, 'files')
                  onClose()
                }}
              >
                <LuUpload size={13} /> {t('files.uploadFiles')}
              </button>
              <button
                style={menuItem}
                {...menuHover}
                data-testid="upload-folder"
                onClick={() => {
                  onPickFiles(context.entry.path, 'folder')
                  onClose()
                }}
              >
                <LuFolderUp size={13} /> {t('files.uploadFolder')}
              </button>
            </>
          )}

          {/* Categories hang off a *system* folder. The server decides
              which folders those are — a container holds systems, so its
              children get the option and it does not, however deeply the
              containers nest. */}
          {context.entry.category_host && canWriteInside && (
            <button
              style={menuItem}
              {...menuHover}
              data-testid="scaffold-categories"
              onClick={() => {
                void onScaffold(context.entry.path)
                onClose()
              }}
            >
              <LuLayoutGrid size={13} /> {t('files.scaffoldCategories')}
            </button>
          )}

          {!split && (
            <MenuSubmenu
              label={t('files.pinFolder')}
              icon={<LuPanelRight size={13} />}
              itemStyle={menuItem}
              hoverProps={menuHover}
              testId="pin-submenu"
            >
              {(['right', 'left', 'top', 'bottom'] as const).map((edge) => {
                const Icon = SPLIT_ICONS[edge]
                return (
                  <button
                    key={edge}
                    style={menuItem}
                    {...menuHover}
                    data-testid={`pin-${edge}`}
                    onClick={() => {
                      onPin(context.entry.path, edge)
                      onClose()
                    }}
                  >
                    <Icon size={13} /> {t(`files.pin.${edge}`)}
                  </button>
                )
              })}
            </MenuSubmenu>
          )}

          {/* Markers are files written into the folder. */}
          {canWriteInside && (
            <>
              <div style={{ borderTop: '1px solid var(--border)', margin: '4px 0' }} />

              {/* Container kinds only mean something where a game system
              belongs — inside books/, at a depth the scanner reads systems
              at. The server decides which folders those are (the nesting
              rule lives with the scanner), so a maps/ or tokens/ folder, or
              a category folder inside a system, is never offered a marker
              the next scan would ignore. A folder that somehow carries one
              anyway still shows the submenu, so it can be cleared. */}
              {(context.entry.accepts_container_kind || context.entry.container_kind) && (
                <MenuSubmenu
                  label={t('files.changeContainerKind')}
                  icon={<LuBoxes size={13} />}
                  itemStyle={menuItem}
                  hoverProps={menuHover}
                  testId="container-submenu"
                >
                  {availableKinds(context.entry, takenSingletons).map((k) => (
                    <button
                      key={k || 'none'}
                      {...menuHover}
                      data-testid={`kind-${k || 'none'}`}
                      style={menuItem}
                      onClick={() => {
                        void onToggleMarker(context.entry, { containerKind: k })
                        onClose()
                      }}
                    >
                      {k ? t(`files.kind.${k}`) : t('files.kind.none')}
                    </button>
                  ))}
                </MenuSubmenu>
              )}

              {/* A separate toggle rather than a container kind: it says what
              the images in here are for, not how the folder's children
              relate to each other, and it applies at any depth under
              tokens/. */}
              {(context.entry.accepts_frames_marker || context.entry.frames_container) && (
                <button
                  style={menuItem}
                  {...menuHover}
                  data-testid="toggle-frames"
                  onClick={() => {
                    void onToggleMarker(context.entry, {
                      framesContainer: !context.entry.frames_container,
                    })
                    onClose()
                  }}
                >
                  <LuFrame size={13} />{' '}
                  {context.entry.frames_container ? t('files.unmarkFrames') : t('files.markFrames')}
                </button>
              )}

              <button
                style={menuItem}
                {...menuHover}
                onClick={() => {
                  void onToggleMarker(context.entry, { nsfw: !context.entry.nsfw })
                  onClose()
                }}
              >
                {context.entry.nsfw ? t('files.markSfw') : t('files.markNsfw')}
              </button>
            </>
          )}
        </>
      )}

      {/* Move / rename / delete last, behind a divider: they change the
          bytes on disk rather than the record, and one of them cannot be
          undone. Rename appears here too rather than at the top, so the
          three file operations read as one group. */}
      <div style={{ borderTop: '1px solid var(--border)', margin: '4px 0' }} />
      {contextLinked && <LinkedNote entry={context.entry} />}
      {!contextLinked && canMove && (
        <>
          <button
            style={menuItem}
            {...menuHover}
            data-testid="move-entry"
            onClick={() => {
              onMove([context.entry])
              onClose()
            }}
          >
            <LuFolderInput size={13} /> {t('files.moveTo')}
          </button>
          <button
            style={menuItem}
            {...menuHover}
            data-testid="rename-entry"
            onClick={() => {
              onRename(context.entry)
              onClose()
            }}
          >
            <LuPencil size={13} /> {t('files.rename')}
          </button>
        </>
      )}
      {/* Offered on a linked or read-only entry too: there the dialog can only
          forget the rows, never delete the files. */}
      <button
        style={{ ...menuItem, color: 'var(--danger)' }}
        {...menuHover}
        data-testid="delete-entry"
        onClick={() => {
          onDelete(context.entry)
          onClose()
        }}
      >
        <LuTrash2 size={13} /> {t('files.delete')}
      </button>
    </ContextMenu>
  )
}
