import { useState, useEffect, useCallback, useRef } from 'react'
import { useSearchParams } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { LuTags } from 'react-icons/lu'
import { tags as tagsApi, type Schema } from '../api'
import usePagedLists from '../hooks/usePagedLists'
import { useAuth } from '../context/AuthContext'
import { useFavorites } from '../context/FavoritesContext'
import PageLoader from '../components/PageLoader'
import Spinner from '../components/Spinner'
import LoadError from '../components/LoadError'
import useAsyncAction from '../hooks/useAsyncAction'
import DownloadArchiveModal from '../components/DownloadArchiveModal'
import type { DownloadRequest } from '../components/tags/tagDownload'
import TagDetail from '../components/tags/TagDetail'
import TagList from '../components/tags/TagList'
import usePageTitle from '../hooks/usePageTitle'

type TagListItem = Schema<'TagListItem'>
type TagDetailData = Schema<'TagItemsResponse'>
type TagItem = TagDetailData['items'][number]

/**
 * Tags management + tagged-items browser (issue #235).
 *
 * Left: a bordered panel listing every tag grouped by category (Shared first),
 * with a favorite heart, usage count, text filter, a favorites-only toggle, and
 * name/count sorting within each group. Right: the selected tag's items. The
 * layout collapses to a single column on narrow screens. The selected tag is
 * mirrored to ?tag= so tag chips elsewhere deep-link here.
 */
export default function TagsView() {
  const { t } = useTranslation()
  const { user } = useAuth()!
  const { isFavorite, toggleFavorite } = useFavorites()
  const isEditor = user?.role === 'admin' || user?.role === 'gm'

  const [searchParams, setSearchParams] = useSearchParams()
  const activeTag = searchParams.get('tag') || null

  const [allTags, setAllTags] = useState<TagListItem[] | null>(null)
  const [tagsLoadFailed, setTagsLoadFailed] = useState(false)
  // Rename, delete and favourite failures, shown above the lists.
  const { run: runAction, error: actionError } = useAsyncAction()
  const [detail, setDetail] = useState<TagDetailData | null>(null) // { internal, display, category, items, folders }
  const [detailLoading, setDetailLoading] = useState(false)
  const [renaming, setRenaming] = useState(false)
  const [renameValue, setRenameValue] = useState('')
  // { title, params } for the archive modal, or null — same shape the media
  // galleries use, so the shared modal is reused as-is (issue #401).
  const [downloadModal, setDownloadModal] = useState<DownloadRequest | null>(null)
  // Named after the selected tag once it has loaded, so the tab (and a screen
  // reader's page announcement) says which tag is open.
  usePageTitle(detail ? `${detail.display} - ${t('tags.title')}` : t('tags.title'))

  const loadTags = useCallback(() => {
    setTagsLoadFailed(false)
    tagsApi
      .list()
      .then((r) => setAllTags(r.tags))
      .catch(() => setTagsLoadFailed(true))
  }, [])

  useEffect(() => {
    loadTags()
  }, [loadTags])

  const selectTag = useCallback(
    (internal: string | null) => {
      setSearchParams(internal ? { tag: internal } : {}, { replace: true })
    },
    [setSearchParams]
  )

  useEffect(() => {
    if (!activeTag) {
      setDetail(null)
      return
    }
    setDetailLoading(true)
    setRenaming(false)
    // The summary alone: per-type counts and the tagged folders. Each section
    // pages in its own items as it is opened (issue #221).
    tagsApi
      .items(activeTag, undefined, { limit: 0 })
      .then((r) => setDetail(r))
      .catch(() => setDetail(null))
      .finally(() => setDetailLoading(false))
  }, [activeTag])

  // Whether a tag is favorited comes from the shared favorites context (so it
  // stays in sync with the favorites page); fall back to the list's is_favorite.
  const tagFavorited = useCallback(
    (tg: Pick<TagListItem, 'internal' | 'is_favorite'>) =>
      isFavorite('tag', tg.internal) || tg.is_favorite,
    [isFavorite]
  )

  // What the selected tag covers, said once its summary has loaded: picking a
  // tag in the list leaves focus there, so the detail pane changing beside it
  // would otherwise go unnoticed.
  const detailTotal = detail
    ? Object.values(detail.counts || {}).reduce((n: number, c: number) => n + c, 0) +
      (detail.folders || []).reduce((n, g) => n + g.count, 0)
    : 0

  const toggleTagFavorite = (tg: Pick<TagListItem, 'internal' | 'is_favorite'>) => {
    const setFlag = (value: TagListItem['is_favorite']) =>
      setAllTags((prev) =>
        prev
          ? prev.map((x) => (x.internal === tg.internal ? { ...x, is_favorite: value } : x))
          : prev
      )
    // Optimistically flip the flag in the local list, and put it back if the
    // server refuses.
    setFlag(!tagFavorited(tg))
    void runAction(async () => {
      try {
        await toggleFavorite('tag', tg.internal)
      } catch (err) {
        setFlag(tg.is_favorite)
        throw err
      }
    })
  }

  // The list is given the same callbacks for as long as it is shown: it redraws
  // for a change of tags, not for every change on this page.
  const latest = useRef({ selectTag, toggleTagFavorite })
  latest.current = { selectTag, toggleTagFavorite }
  const pickTag = useCallback((internal: string) => latest.current.selectTag(internal), [])
  const toggleListed = useCallback((tg: TagListItem) => latest.current.toggleTagFavorite(tg), [])

  const saveRename = () => {
    const next = renameValue.trim()
    if (!next || !detail) return
    void runAction(async () => {
      const updated = await tagsApi.rename(detail.internal, next)
      setRenaming(false)
      loadTags()
      // The internal key can change (typo fix) or merge into an existing tag;
      // re-select by the returned internal so the URL + detail stay in sync.
      if (updated.internal !== detail.internal) selectTag(updated.internal)
      else setDetail((d) => ({ ...d!, display: updated.display }))
    })
  }

  const deleteTag = () => {
    if (!detail) return
    if (!window.confirm(t('tags.confirmDelete', { tag: detail.display }))) return
    void runAction(async () => {
      await tagsApi.remove(detail.internal)
      selectTag(null)
      loadTags()
    })
  }

  // One paged list per type section and per tagged folder, dropped whenever a
  // different tag is selected.
  const fetchTagPage = useCallback(
    (key: string, offset: number, limit: number) => {
      const [kind, type, folder] = key.split('\u0000')
      const request: Promise<{ total: number; items?: TagItem[] }> =
        kind === 'type'
          ? tagsApi.items(activeTag!, type, { limit, offset })
          : tagsApi.folderItems(activeTag!, type, folder, { limit, offset })
      return request.then((r) => ({ total: r.total, rows: r.items || [] }))
    },
    [activeTag]
  )
  const tagPages = usePagedLists(fetchTagPage, activeTag || '')
  const loadTagList = useCallback(
    (key: string) => (tagPages.get(key) ? tagPages.loadMore(key) : tagPages.ensure(key)),
    [tagPages]
  )

  if (allTags === null && tagsLoadFailed) return <LoadError onRetry={loadTags} />

  if (allTags === null) {
    return <PageLoader />
  }

  return (
    // `minHeight: 0` (not `100%`) all the way down is what lets the two panels
    // below claim the remaining height and scroll independently, rather than
    // growing the page and sharing one scrollbar.
    <div
      className="fade-in"
      style={{ display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0 }}
    >
      <div
        style={{
          padding: 24,
          maxWidth: 1200,
          width: '100%',
          margin: '0 auto',
          boxSizing: 'border-box',
          flex: 1,
          minHeight: 0,
          display: 'flex',
          flexDirection: 'column',
        }}
      >
        <h1
          style={{
            fontSize: 28,
            fontWeight: 600,
            marginTop: 0,
            marginBottom: 24,
            display: 'flex',
            alignItems: 'center',
            gap: 10,
            flexShrink: 0,
          }}
        >
          <LuTags size={24} color="var(--gold)" /> {t('tags.title')}
        </h1>

        {actionError && (
          <p role="alert" style={{ color: 'var(--danger)', fontSize: 14, margin: '0 0 12px' }}>
            {actionError}
          </p>
        )}

        <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
          {activeTag && detail && !detailLoading
            ? `${detail.display}: ${t('a11y.discover.itemCount', { count: detailTotal })}`
            : ''}
        </div>

        {allTags.length === 0 ? (
          <div style={{ padding: 40, textAlign: 'center', color: 'var(--text-muted)' }}>
            <div style={{ fontSize: 18, fontWeight: 500, marginBottom: 8 }}>{t('tags.empty')}</div>
            <div style={{ fontSize: 14 }}>{t('tags.emptyHint')}</div>
          </div>
        ) : (
          <div className="tags-layout">
            <TagList
              tags={allTags}
              activeTag={activeTag}
              isFavorite={tagFavorited}
              onSelect={pickTag}
              onToggleFavorite={toggleListed}
            />

            {/* Selected tag detail */}
            <section
              aria-labelledby={detail ? 'tag-detail-title' : undefined}
              className="tags-detail-panel"
              style={{ minWidth: 0, overflowY: 'auto' }}
            >
              {!activeTag && (
                <div style={{ color: 'var(--text-muted)', padding: 20 }}>{t('tags.allTags')}</div>
              )}
              {activeTag && detailLoading && (
                <div style={{ padding: 20 }}>
                  <Spinner size={24} />
                </div>
              )}
              {activeTag && !detailLoading && detail && (
                <TagDetail
                  detail={detail}
                  isEditor={isEditor}
                  renaming={renaming}
                  renameValue={renameValue}
                  setRenameValue={setRenameValue}
                  setRenaming={setRenaming}
                  saveRename={saveRename}
                  deleteTag={deleteTag}
                  favorited={isFavorite('tag', detail.internal)}
                  onToggleFavorite={() =>
                    toggleTagFavorite({ internal: detail.internal, is_favorite: false })
                  }
                  pages={tagPages}
                  onLoad={loadTagList}
                  onDownload={setDownloadModal}
                />
              )}
            </section>
          </div>
        )}
      </div>

      {downloadModal && (
        <DownloadArchiveModal
          title={downloadModal.title}
          params={downloadModal.params}
          onClose={() => setDownloadModal(null)}
        />
      )}
    </div>
  )
}
