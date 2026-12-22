import { useMemo, useRef } from 'react'
import type { FolderEntry, GalleryItem } from './useMediaGallery'

/**
 * Each folder's own share of the gallery's collapsed keys: the folder itself and
 * the subfolders under it.
 *
 * Opening or closing one folder replaces the whole set. A folder it says nothing
 * new about keeps the very set it had, so it is not drawn again for it.
 */
export default function useOwnCollapsed<T extends GalleryItem>(
  collapsed: Set<string>,
  entries: readonly FolderEntry<T>[]
): Map<string, Set<string>> {
  const before = useRef(new Map<string, Set<string>>())
  return useMemo(() => {
    const next = new Map<string, Set<string>>()
    for (const [folder, subfolders] of entries) {
      const own = new Set<string>()
      if (collapsed.has(folder)) own.add(folder)
      for (const sub of Object.keys(subfolders)) {
        const key = `${folder}::${sub}`
        if (sub && collapsed.has(key)) own.add(key)
      }
      const known = before.current.get(folder)
      const same = known?.size === own.size && [...own].every((key) => known.has(key))
      next.set(folder, same ? known : own)
    }
    before.current = next
    return next
  }, [collapsed, entries])
}
