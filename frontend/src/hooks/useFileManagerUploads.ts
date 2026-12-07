import { useCallback, useRef, useState } from 'react'
import useUploadQueue from './useUploadQueue'
import { uploadEntries } from '../components/files/fileManagerHelpers'

/**
 * The file manager's uploads: the hidden OS pickers, the folder they drop
 * into, the upload queue, and whether its panel is showing.
 */
export function useFileManagerUploads(refreshAll: () => void) {
  // Where a file picker will drop its files, set just before the input opens.
  // null is "not set yet", distinct from '' — the library root, which is a real
  // folder the user can be anchored on.
  const uploadTarget = useRef<string | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const folderInput = useRef<HTMLInputElement>(null)
  const [showUploads, setShowUploads] = useState(false)

  // Refresh once an upload finishes so the new file appears without a manual
  // reload. Debounced by the queue calling this per completed file — a refresh
  // is cheap next to the upload that triggered it.
  const uploads = useUploadQueue({ onFileDone: () => refreshAll() })

  /** Queue a FileList for upload into `destination`. */
  const startUpload = useCallback(
    (fileList: FileList | null, destination: string | null) => {
      // A stray change event that arrives before the picker set a target has no
      // folder to land in. Dropping it is the only honest answer: the previous
      // fallback to `primary.path || 'books'` guessed, and once the pane could
      // be anchored on the library root that guess silently routed files into
      // books/ — somewhere other than where the user put them.
      if (destination == null) return
      const entries = uploadEntries(fileList!)
      if (!entries.length) return
      setShowUploads(true)
      uploads.enqueue(entries, destination)
    },
    [uploads]
  )

  /** Open the OS picker, remembering which folder the files belong in. */
  const pickFiles = useCallback((destination: string, kind: 'files' | 'folder') => {
    uploadTarget.current = destination
    const input = kind === 'folder' ? folderInput.current : fileInput.current
    if (input) {
      input.value = ''
      input.click()
    }
  }, [])

  /** Files dragged in from the desktop, dropped onto a pane. */
  const handleExternalDrop = useCallback(
    (fileList: FileList | null, destination: string | null) => startUpload(fileList, destination),
    [startUpload]
  )

  return {
    uploadTarget,
    fileInput,
    folderInput,
    showUploads,
    setShowUploads,
    uploads,
    startUpload,
    pickFiles,
    handleExternalDrop,
  }
}

export default useFileManagerUploads
