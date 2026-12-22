import { LuMap, LuUser, LuMusic, LuBox } from 'react-icons/lu'
import type { IconType } from 'react-icons'
import type { Schema } from '../../api'
import { trackDetails, trackLabel } from '../audio/trackLabel'

/** The gallery collections, keyed as MEDIA_CONFIGS is. */
export type MediaType = 'map' | 'token' | 'audio' | 'model'

type AudioOut = Schema<'AudioOut'>

/**
 * One gallery item as the list endpoints return it. Every collection shares the
 * map fields; the rest are only on some of them (explicit tokens, audio tags,
 * a model's support state).
 */
export type MediaItem = Schema<'MapOut'> &
  Partial<Pick<Schema<'TokenOut'>, 'is_explicit'>> &
  Partial<
    Pick<
      AudioOut,
      'title' | 'album' | 'artist' | 'duration' | 'disc_number' | 'track_number' | 'has_artwork'
    >
  > & {
    is_presupported?: boolean | null
    is_unsupported?: boolean | null
  }

export type BadgeCorner = 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right'

/** A per-item badge on a gallery card. */
export interface MediaBadge {
  /** The item field that, when truthy, shows the badge. */
  flag: keyof MediaItem
  /** Absolute i18n key; without one the label is read under the config's `i18n`. */
  labelKey?: string
  label: string
  color?: string
  corner?: BadgeCorner
  inlineColor?: string
  footer?: boolean
}

/** One collection's entry in MEDIA_CONFIGS. */
export interface MediaConfig {
  type: MediaType
  collection: string
  i18n: string
  countKey: string
  emptyFilterKey: string
  emptyKey: string
  icon: IconType
  listUrl: string
  foldersUrl: string
  itemUrl: (id: string) => string
  thumbnailUrl: (id: string) => string
  /** The item field saying a thumbnail exists; `has_thumbnail` when left out. */
  thumbnailFlag?: keyof MediaItem
  detailPath: (id: string) => string
  downloadType: string
  archiveType: string
  sessionKey: string
  sortOptions: string[]
  defaultSort?: string
  itemLabel?: (item: MediaItem) => string
  itemDetails?: (item: MediaItem) => string
  /** Grid cell min width, keyed by card size (`comfortable` / `compact`). */
  gridMin: Record<string, string>
  gridGap: number
  thumb: { kind: 'fixedHeight'; height: number } | { kind: 'square' }
  audioFileUrl?: (id: string) => string
  badges: MediaBadge[]
  titleFontSize: number
  listIcon: { width: number; height: number }
}

/** The fields the folder helpers read. */
interface PathItem {
  relative_path?: string | null
  tags?: string[] | null
}

/**
 * Per-entity configuration for the shared media gallery components (MediaCard,
 * MediaFolderGroup, GalleryToolbar) and the useMediaGallery hook.
 *
 * Maps and tokens share ~all of their gallery behaviour; the only differences are
 * captured here: the icon, grid sizing, REST endpoints, i18n key prefix, the
 * collection key in the API payload, and a small set of per-item badges.
 *
 * To add a new media type, add an entry here and render it through the shared
 * components — no new view/card/folder-group files needed.
 */
export const MEDIA_CONFIGS: Record<MediaType, MediaConfig> = {
  map: {
    // Singular type, used for favorites and resource_type payloads.
    type: 'map',
    // Key holding the array of items in the list/folder API responses.
    collection: 'maps',
    // i18n namespace prefix, e.g. t('maps.title').
    i18n: 'maps',
    // Pluralised folder-count key (maps.mapCount / tokens.tokenCount).
    countKey: 'mapCount',
    // Empty-state keys.
    emptyFilterKey: 'noMapsFilter',
    emptyKey: 'noMaps',
    icon: LuMap,
    // REST endpoints.
    listUrl: '/maps',
    foldersUrl: '/map-folders',
    itemUrl: (id: string) => `/maps/${id}`,
    thumbnailUrl: (id: string) => `/maps/${id}/thumbnail`,
    detailPath: (id: string) => `/maps/${id}`,
    downloadType: 'maps',
    archiveType: 'map_folder',
    sessionKey: 'grimoire:maps:collapsed',
    sortOptions: ['name', 'size'],
    // Grid cell min width per card size.
    gridMin: { comfortable: '200px', compact: '140px' },
    gridGap: 16,
    // Card thumbnail layout in grid mode.
    thumb: { kind: 'fixedHeight', height: 140 },
    // Badges shown on a card, keyed by item flag. `corner` badges sit on the
    // thumbnail; `inline` badges render in the list-mode metadata row.
    badges: [
      {
        // variant_count is a number, and the badge system treats any truthy
        // value as "show it" - so 0 hides this without a special case.
        // `footer` rather than a thumbnail corner: this badge is informational
        // rather than a warning, and a corner badge sat over the middle of the
        // art, hiding the part of the map the user is scanning for (issue #405).
        flag: 'variant_count',
        labelKey: 'common.versions',
        label: 'versions',
        // Rendered by VariantBadge, which carries its own muted styling — hence
        // no `inlineColor` here, unlike the corner badges.
        footer: true,
      },
      {
        flag: 'is_archive',
        // Absolute i18n key — the archive label is shared, not per-collection.
        labelKey: 'common.archive',
        label: 'archive',
        color: 'rgba(90,110,160,0.9)',
        corner: 'top-left',
        inlineColor: '#8fa3cc',
      },
      {
        flag: 'is_missing',
        label: 'missing',
        color: 'rgba(200,134,10,0.9)',
        corner: 'bottom-left',
        inlineColor: 'var(--warning)',
      },
    ],
    titleFontSize: 15,
    listIcon: { width: 56, height: 36 },
  },
  token: {
    type: 'token',
    collection: 'tokens',
    i18n: 'tokens',
    countKey: 'tokenCount',
    emptyFilterKey: 'noTokensFilter',
    emptyKey: 'noTokens',
    icon: LuUser,
    listUrl: '/tokens',
    foldersUrl: '/token-folders',
    itemUrl: (id: string) => `/tokens/${id}`,
    thumbnailUrl: (id: string) => `/tokens/${id}/thumbnail`,
    detailPath: (id: string) => `/tokens/${id}`,
    downloadType: 'tokens',
    archiveType: 'token_folder',
    sessionKey: 'grimoire:tokens:collapsed',
    sortOptions: ['name', 'size'],
    gridMin: { comfortable: '130px', compact: '90px' },
    gridGap: 12,
    thumb: { kind: 'square' },
    badges: [
      {
        // variant_count is a number, and the badge system treats any truthy
        // value as "show it" - so 0 hides this without a special case.
        // `footer` rather than a thumbnail corner: this badge is informational
        // rather than a warning, and a corner badge sat over the middle of the
        // art, hiding the part of the map the user is scanning for (issue #405).
        flag: 'variant_count',
        labelKey: 'common.versions',
        label: 'versions',
        // Rendered by VariantBadge, which carries its own muted styling — hence
        // no `inlineColor` here, unlike the corner badges.
        footer: true,
      },
      {
        flag: 'is_archive',
        // Absolute i18n key — the archive label is shared, not per-collection.
        labelKey: 'common.archive',
        label: 'archive',
        color: 'rgba(90,110,160,0.9)',
        corner: 'top-left',
        inlineColor: '#8fa3cc',
      },
      {
        flag: 'is_explicit',
        label: 'explicit',
        color: 'rgba(180,60,60,0.85)',
        corner: 'bottom-right',
        inlineColor: 'var(--danger)',
      },
      {
        flag: 'is_missing',
        label: 'missing',
        color: 'rgba(200,134,10,0.9)',
        corner: 'bottom-left',
        inlineColor: 'var(--warning)',
      },
    ],
    titleFontSize: 13,
    listIcon: { width: 40, height: 40 },
  },
  audio: {
    type: 'audio',
    collection: 'audio',
    i18n: 'audio',
    countKey: 'audioCount',
    emptyFilterKey: 'noAudioFilter',
    emptyKey: 'noAudio',
    icon: LuMusic,
    listUrl: '/audio',
    foldersUrl: '/audio-folders',
    itemUrl: (id: string) => `/audio/${id}`,
    // Audio uses folder/embedded artwork in place of a generated thumbnail.
    thumbnailUrl: (id: string) => `/audio/${id}/artwork?size=thumb`,
    thumbnailFlag: 'has_artwork',
    detailPath: (id: string) => `/audio/${id}`,
    downloadType: 'audio',
    archiveType: 'audio_folder',
    sessionKey: 'grimoire:audio:collapsed',
    // Album order - folder, disc, track, then name - is the default (issue #494).
    sortOptions: ['track', 'title', 'name', 'duration', 'size'],
    defaultSort: 'track',
    // Rows read the tags: `03 · Title`, then `artist · album · duration`.
    // Audio items always carry their tags, which these two read.
    itemLabel: trackLabel as (item: MediaItem) => string,
    itemDetails: trackDetails as (item: MediaItem) => string,
    gridMin: { comfortable: '200px', compact: '140px' },
    gridGap: 16,
    thumb: { kind: 'square' },
    // Inline play/pause button overlaid on the card artwork.
    audioFileUrl: (id: string) => `/audio/${id}/file`,
    badges: [
      {
        // variant_count is a number, and the badge system treats any truthy
        // value as "show it" - so 0 hides this without a special case.
        // `footer` rather than a thumbnail corner: this badge is informational
        // rather than a warning, and a corner badge sat over the middle of the
        // art, hiding the part of the map the user is scanning for (issue #405).
        flag: 'variant_count',
        labelKey: 'common.versions',
        label: 'versions',
        // Rendered by VariantBadge, which carries its own muted styling — hence
        // no `inlineColor` here, unlike the corner badges.
        footer: true,
      },
      {
        flag: 'is_archive',
        // Absolute i18n key — the archive label is shared, not per-collection.
        labelKey: 'common.archive',
        label: 'archive',
        color: 'rgba(90,110,160,0.9)',
        corner: 'top-left',
        inlineColor: '#8fa3cc',
      },
      {
        flag: 'is_missing',
        label: 'missing',
        color: 'rgba(200,134,10,0.9)',
        corner: 'bottom-left',
        inlineColor: 'var(--warning)',
      },
    ],
    titleFontSize: 14,
    listIcon: { width: 40, height: 40 },
  },
  model: {
    type: 'model',
    collection: 'models',
    i18n: 'models',
    countKey: 'modelCount',
    emptyFilterKey: 'noModelsFilter',
    emptyKey: 'noModels',
    icon: LuBox,
    listUrl: '/models',
    foldersUrl: '/model-folders',
    itemUrl: (id: string) => `/models/${id}`,
    // Only .stl is rendered server-side (see indexer/stl_render.py); every other
    // model format falls back to the placeholder, exactly like an archive.
    thumbnailUrl: (id: string) => `/models/${id}/thumbnail`,
    detailPath: (id: string) => `/models/${id}`,
    downloadType: 'models',
    archiveType: 'model_folder',
    sessionKey: 'grimoire:models:collapsed',
    sortOptions: ['name', 'size'],
    gridMin: { comfortable: '160px', compact: '110px' },
    gridGap: 14,
    thumb: { kind: 'square' },
    badges: [
      {
        // variant_count is a number, and the badge system treats any truthy
        // value as "show it" - so 0 hides this without a special case.
        // `footer` rather than a thumbnail corner: this badge is informational
        // rather than a warning, and a corner badge sat over the middle of the
        // art, hiding the part of the map the user is scanning for (issue #405).
        flag: 'variant_count',
        labelKey: 'common.versions',
        label: 'versions',
        // Rendered by VariantBadge, which carries its own muted styling — hence
        // no `inlineColor` here, unlike the corner badges.
        footer: true,
      },
      {
        // Presupported vs unsupported is the distinction a 3D-print library is
        // actually organised around, so both states get a badge. They come from
        // the backend as two booleans rather than one tri-state field, so a
        // model whose support state is unknown shows neither badge instead of
        // being silently claimed as one or the other.
        flag: 'is_presupported',
        label: 'presupported',
        color: 'rgba(56,142,96,0.9)',
        corner: 'top-right',
        inlineColor: 'var(--success)',
      },
      {
        flag: 'is_unsupported',
        label: 'unsupported',
        color: 'rgba(120,110,150,0.9)',
        corner: 'top-right',
        inlineColor: '#a99fd0',
      },
      {
        flag: 'is_archive',
        // Absolute i18n key — the archive label is shared, not per-collection.
        labelKey: 'common.archive',
        label: 'archive',
        color: 'rgba(90,110,160,0.9)',
        corner: 'top-left',
        inlineColor: '#8fa3cc',
      },
      {
        flag: 'is_missing',
        label: 'missing',
        color: 'rgba(200,134,10,0.9)',
        corner: 'bottom-left',
        inlineColor: 'var(--warning)',
      },
    ],
    titleFontSize: 13,
    listIcon: { width: 40, height: 40 },
  },
}

/** The book collections a gallery can also read folders from (issue #1008). */
export type Shelf = 'books' | 'armory'

const SHELVES: Record<string, Shelf> = { books: 'books', armory: 'armory', armoury: 'armory' }

/**
 * The book collection a library-relative path (or a gallery folder) starts in,
 * or null. With "Show book-folder media in the galleries" on, a map in
 * `books/D&D 5e/Maps/` is also a gallery item, and the gallery names its folder
 * by that whole path - `books/D&D 5e/Maps` - so it never merges with
 * `maps/D&D 5e/Maps` and can say where it lives.
 */
export const shelfOf = (path: string | null | undefined): Shelf | null => {
  const head = (path || '').replace(/\\/g, '/').replace(/^\/+/, '').split('/')[0].toLowerCase()
  return SHELVES[head] ?? null
}

/**
 * A gallery folder's path from the library root, as the rescan scope takes it.
 * An own folder named like a shelf already carries its collection (see
 * `folderParts`), so it is not added twice.
 */
export const libraryPathOf = (collection: string, folder: string): string => {
  if (shelfOf(folder)) return folder
  const [head, ...rest] = folder.split('/')
  if (rest.length && head.toLowerCase() === collection.toLowerCase()) {
    return `${collection}/${rest.join('/')}`
  }
  return `${collection}/${folder}`
}

/**
 * An item's folder segments as the gallery names it: the collection's own
 * folder dropped, a book shelf's kept whole (see `shelfOf`). An own folder that
 * would then read like a shelf - `maps/Armory/Keep` - or like the collection
 * itself keeps its collection in front, lowercased, so the two never merge.
 * Mirrors the backend's `own_gallery_key`.
 */
const folderParts = (item: PathItem): string[] => {
  const parts = (item.relative_path || '').replace(/\\/g, '/').split('/').slice(0, -1)
  if (shelfOf(item.relative_path)) return parts
  const rest = parts.slice(1)
  const head = (rest[0] ?? '').toLowerCase()
  if (rest.length && (SHELVES[head] || head === parts[0].toLowerCase())) {
    return [parts[0].toLowerCase(), ...rest]
  }
  return rest
}

/** Folder path helpers — interpret `relative_path` as `<collection>/<top>/<sub>/<file>`. */
export const getFolderPath = (item: PathItem): string => folderParts(item).join('/')

export const getTopFolder = (item: PathItem): string => {
  const parts = folderParts(item)
  return parts.length > 0 ? parts[0] : '(Root)'
}

export const getSubPath = (item: PathItem): string => folderParts(item).slice(1).join('/')

/**
 * Every folder path that owns an item, from its own folder up to the top-level
 * one. `Fall Of Blackbottom/Alleyways` yields ['Fall Of Blackbottom/Alleyways',
 * 'Fall Of Blackbottom'], so a tag set on an ancestor folder reaches the items
 * nested below it.
 */
export const getFolderAncestors = (item: PathItem): string[] => {
  const parts = folderParts(item)
  const out: string[] = []
  for (let i = parts.length; i > 0; i--) out.push(parts.slice(0, i).join('/'))
  return out
}

/**
 * An item's effective tags: its own plus the tags of every folder above it.
 * Folder tags are inherited down the tree (issue: a tag on a parent folder must
 * apply to maps in its subfolders), and the backend's tag counting already
 * resolves folder tags through ancestor paths — this matches that behaviour in
 * the gallery. Returned de-duplicated case-insensitively, own tags first.
 */
export const getEffectiveTags = (
  item: PathItem,
  folderTags: Record<string, string[]> = {}
): string[] => {
  const out: string[] = []
  const seen = new Set<string>()
  const push = (tag: string) => {
    const lower = String(tag).toLowerCase()
    if (!seen.has(lower)) {
      seen.add(lower)
      out.push(tag)
    }
  }
  ;(item.tags || []).forEach(push)
  for (const path of getFolderAncestors(item)) (folderTags[path] || []).forEach(push)
  return out
}
