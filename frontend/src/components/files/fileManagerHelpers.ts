import type { TFunction } from 'i18next'
import type { Schema } from '../../api'
import type { UploadEntry } from '../../hooks/useUploadQueue'
import { CONTAINER_KINDS, SINGLETON_KINDS, type Flash } from './fileManagerShared'

type BrowseEntry = Schema<'BrowseEntry'>

/**
 * The kinds this folder can be changed *to*. Two exclusions:
 *
 *  * its current kind, since the submenu is a list of changes to make and
 *    picking the kind it already has does nothing;
 *  * singleton kinds another folder already claims, so the menu never offers
 *    a second "one-page RPGs" collection the API would then refuse.
 */
export function availableKinds(
  entry: BrowseEntry,
  takenSingletons: Record<string, unknown>
): string[] {
  const current = entry.container_kind || ''
  return CONTAINER_KINDS.filter((k) => {
    if (k === current) return false
    if (!k || !SINGLETON_KINDS.has(k)) return true
    const holder = takenSingletons[k]
    return !holder || holder === entry.path
  })
}

/** Turn a picked or dropped FileList into upload-queue entries. */
export function uploadEntries(fileList: FileList): UploadEntry[] {
  return [...fileList].map((file) => {
    // A folder pick reports each file's path within the dropped folder;
    // strip the file name to get the sub-directory to recreate.
    const rel = file.webkitRelativePath || ''
    const relativeDir = rel.includes('/') ? rel.slice(0, rel.lastIndexOf('/')) : ''
    return { file, relativeDir }
  })
}

/** The path a file or folder at `path` has once renamed to `newName`. */
export function renamedPath(path: string, newName: string): string {
  const parent = path.includes('/') ? path.slice(0, path.lastIndexOf('/') + 1) : ''
  return `${parent}${newName}`
}

/** The flash banner reporting how a move went. */
export function moveResultFlash(res: Schema<'MoveResponse'>, t: TFunction): Flash {
  if (res.count && !res.skipped.length) {
    return { tone: 'ok', text: t('files.movedCount', { count: res.count }) }
  } else if (res.count) {
    return {
      tone: 'warn',
      text: t('files.movedWithSkips', { count: res.count, skipped: res.skipped.length }),
    }
  }
  // Every item was refused. Surface the first reason rather than a bare
  // "0 moved", which gives the user nothing to act on.
  return {
    tone: 'warn',
    text: (res.skipped[0]?.reason as string | undefined) || t('files.nothingMoved'),
  }
}

/**
 * The message reporting a delete.
 *
 * Which of the two deletes ran is read from the response rather than from what
 * the dialog was asked to do, so the message describes what actually happened.
 * A soft remove counts records, not files: no file was touched, and reporting
 * "and 0 file(s)" would read as a failure.
 */
export function deletedText(
  res: Schema<'DeleteResponse'>,
  entry: BrowseEntry,
  t: TFunction
): string {
  const removedFiles = res.files_deleted !== false
  if (!entry.is_dir) {
    return removedFiles
      ? t('files.fileDeleted', { name: entry.name })
      : t('files.fileRemoved', { name: entry.name })
  } else if (removedFiles) {
    return t('files.folderDeletedCount', { name: entry.name, count: res.files || 0 })
  }
  return t('files.folderRemovedCount', { name: entry.name, count: res.records || 0 })
}

/**
 * The notice for a finished delete. A delete that was saved but could not
 * remove everything from disk (`leftover`) says so as a warning: what is left
 * stays hidden, and the next library scan removes it.
 */
export function deletedFlash(
  res: Schema<'DeleteResponse'>,
  entry: BrowseEntry,
  t: TFunction
): Flash {
  const text = deletedText(res, entry, t)
  if (res.leftover) return { tone: 'warn', text: `${text} ${t('files.deleteLeftover')}` }
  return { tone: 'ok', text }
}
