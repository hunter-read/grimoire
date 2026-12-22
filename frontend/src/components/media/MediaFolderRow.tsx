import { memo, useRef, useState } from 'react'
import MediaFolderGroup from './MediaFolderGroup'
import type { MediaFolderGroupProps } from './MediaFolderGroup'
import useFolderHeight from '../../hooks/useFolderHeight'
import useNearViewport from '../../hooks/useNearViewport'

// What a folder far from view is given in place of the whole gallery's state, so
// selecting an item or typing a search does not redraw it.
const FAR = {
  brief: true,
  bulkMode: false,
  selectedIds: new Set<string>(),
  selectedFolderPaths: new Set<string>(),
  folderTags: {},
  editingFolder: null,
  folderHref: undefined,
  isPinned: undefined,
  onTogglePin: undefined,
} satisfies Partial<MediaFolderGroupProps>

export interface MediaFolderRowProps extends Omit<
  MediaFolderGroupProps,
  'brief' | 'onEditingTags'
> {
  /** Set on the first folder of a letter: what the thumb index jumps to. */
  anchorId?: string
  anchorKey?: string
}

/**
 * One folder of the grouped gallery's long list.
 *
 * A library can hold hundreds of folders, so only those near the viewport are
 * drawn in full; the rest are a heading held at the height the drawn ones are
 * measured at. Every heading is still in the page, so heading navigation,
 * find-in-page and the letter rail reach folders that are not drawn yet.
 *
 * An open folder that has been drawn stays drawn until it is closed: its height
 * depends on what it has loaded, and swapping it for a guess would move the
 * page under the reader. One whose tags are being edited stays drawn too, so
 * what has been typed is not lost.
 */
function MediaFolderRow({ anchorId, anchorKey, ...group }: MediaFolderRowProps) {
  const ref = useRef<HTMLDivElement>(null)
  const near = useNearViewport(ref)
  const drawnOpen = useRef(false)
  const open = !group.collapsed.has(group.folder)
  const [editingTags, setEditingTags] = useState(false)
  const full = near || editingTags || (open && drawnOpen.current)
  drawnOpen.current = full && open
  useFolderHeight(ref, full && !open, group.bulkMode ? 'select' : 'browse')

  return (
    <div ref={ref} id={anchorId} data-index-key={anchorKey}>
      <MediaFolderGroup {...group} {...(full ? undefined : FAR)} onEditingTags={setEditingTags} />
    </div>
  )
}

export default memo(MediaFolderRow)
