import { useState, useRef, useCallback } from 'react'
import { Link, useParams, useNavigate, useLocation } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { LuArrowLeft, LuInfo, LuChevronDown, LuWand } from 'react-icons/lu'
import { useAuth } from '../../context/AuthContext'
import useImageGestures from '../../hooks/useImageGestures'
import useImagePrefetch from '../../hooks/useImagePrefetch'
import useSiblingNavigation from '../../hooks/useSiblingNavigation'
import useIsMobile from '../../hooks/useIsMobile'
import usePageTitle from '../../hooks/usePageTitle'
import { mediaDisplayName } from '../../utils/mediaDisplayName'

import api, { mediaUrl } from '../../api'
import type { Schema } from '../../api'
import Spinner from '../Spinner'
import LoadError from '../LoadError'
import useCancellableFetch from '../../hooks/useCancellableFetch'
import useAsyncAction from '../../hooks/useAsyncAction'
import { formatSize } from '../../utils'
import InlineTagEditor from '../maps/InlineTagEditor'
import VariantPicker from '../VariantPicker'
import DownloadVersionButton from '../DownloadVersionButton'
import DetailMoreMenu from '../media/DetailMoreMenu'
import useSendMenuItems from '../connectors/useSendMenuItems'
import MetaRow from '../MetaRow'
import ShelfLocationRow from '../media/ShelfLocationRow'
import { getFolderPath } from '../media/mediaConfig'
import TagSection from '../TagSection'
import ArchivePlaceholder from '../media/ArchivePlaceholder'
import LoopingVideoPane from '../media/LoopingVideoPane'
import SiblingNavButtons from '../media/SiblingNavButtons'
import SiblingPosition from '../media/SiblingPosition'
import { isArchiveMedia } from '../../constants'

export default function TokenDetailView() {
  const { tokenId } = useParams()
  const navigate = useNavigate()
  const location = useLocation()
  // See MapDetailView: guests reach this view from a campaign resource row and
  // have no /tokens browse route to go back to (issue #361).
  const backPathRef = useRef(location.state?.from ?? null)
  // Going back is a *return* to the gallery, so it restores the filters the user
  // had rather than re-applying their saved default over them.
  const backPath = backPathRef.current || '/tokens'
  const { t } = useTranslation()
  const { user } = useAuth()!
  const isMobilePhone = useIsMobile(640)
  const canEdit = user?.role === 'admin' || user?.role === 'gm'
  // Only the response for the item on screen lands, and a failure shows instead
  // of a spinner that never ends.
  const {
    data: token,
    setData: setToken,
    error: loadError,
    reload,
  } = useCancellableFetch<Schema<'TokenDetailResponse'>>(`/tokens/${tokenId}`)
  const [editingTokenTags, setEditingTokenTags] = useState(false)
  const [editingFolderTags, setEditingFolderTags] = useState(false)
  const [showDetails, setShowDetails] = useState(false)
  const imagePane = useRef<HTMLDivElement>(null)
  // A failed edit says so in the sidebar and leaves the value as it was, rather
  // than looking saved until the next reload.
  const { run: runSave, error: saveError } = useAsyncAction()

  const tokenDetailPath = useCallback((id: string) => `/tokens/${id}`, [])
  const {
    siblings,
    index: siblingIdx,
    hasPrev,
    hasNext,
    onPrev,
    onNext,
  } = useSiblingNavigation({
    item: token,
    id: tokenId,
    listUrl: '/tokens',
    listKey: 'tokens',
    detailPath: tokenDetailPath,
    navigate,
    get: api.get,
  })

  const { imageStyle } = useImageGestures({
    onNext,
    onPrev,
    containerRef: imagePane,
    resetKey: tokenId,
  })

  // Warm the cache for neighbouring tokens so prev/next feels instant. Not for
  // an animated one: an image preload would fetch the whole video for nothing.
  const tokenFileUrl = useCallback(
    (tok: { id: string; is_video?: boolean }) =>
      tok.is_video ? null : mediaUrl(`/tokens/${tok.id}/file`),
    []
  )
  useImagePrefetch(siblings, siblingIdx, tokenFileUrl)
  usePageTitle(token?.filename ?? null)

  const sendItems = useSendMenuItems(
    tokenId ? { kind: 'token', id: tokenId } : null,
    token?.filename ?? ''
  )

  if (loadError) return <LoadError notFound={loadError.notFound} onRetry={reload} />

  if (!token)
    return (
      <div style={{ padding: 40, textAlign: 'center' }}>
        <Spinner size={32} />
      </div>
    )

  // The gallery folder: a book shelf's whole path for an item read from one.
  const folder = getFolderPath(token).split('/').join(' / ') || null

  const currentFolderTags = token.folder_tags ?? []
  const isArchive = isArchiveMedia(token)
  const isVideo = !isArchive && Boolean(token.is_video)

  const saveTokenTags = async (tags: string[]) => {
    await runSave(async () => {
      await api.patch(`/tokens/${tokenId}`, { tags })
      setToken({ ...token, tags })
      setEditingTokenTags(false)
    })
  }

  const saveFolderTags = async (tags: string[]) => {
    await runSave(async () => {
      await api.patch('/token-folders', { path: token.folder_path, tags })
      setToken({ ...token, folder_tags: tags })
      setEditingFolderTags(false)
    })
  }

  const toggleExplicit = async () => {
    const next = !token.is_explicit
    await runSave(async () => {
      await api.patch(`/tokens/${tokenId}`, { is_explicit: next })
      setToken({ ...token, is_explicit: next })
    })
  }

  return (
    <div className="fade-in" style={{ display: 'flex', flexDirection: 'column', height: '100%' }}>
      {/* Toolbar */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 12,
          padding: '10px 20px',
          background: 'var(--bg-panel)',
          borderBottom: '1px solid var(--border)',
          flexShrink: 0,
          flexWrap: 'wrap',
        }}
      >
        {/* A link, since it goes somewhere. */}
        <Link
          to={backPath}
          state={{ restoreView: true }}
          aria-label={t('tokens.detail.back')}
          style={{
            color: 'var(--text-dim)',
            fontSize: 15,
            display: 'flex',
            alignItems: 'center',
            gap: 5,
          }}
        >
          <LuArrowLeft size={15} /> {!isMobilePhone && t('common.back')}
        </Link>
        <div style={{ width: 1, height: 20, background: 'var(--border)' }} />
        <h1
          style={{
            margin: 0,
            fontFamily: 'inherit',
            letterSpacing: 'normal',
            color: 'var(--text)',
            fontSize: 16,
            fontWeight: 500,
            flex: 1,
            minWidth: 0,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
        >
          {token.filename}
        </h1>
        <SiblingPosition
          index={siblingIdx}
          total={siblings.length}
          label={t('tokens.detail.position', {
            current: siblingIdx + 1,
            total: siblings.length,
          })}
        />
        {isMobilePhone && (
          <button
            onClick={() => setShowDetails((v) => !v)}
            title={t('tokens.detail.details')}
            aria-label={t('tokens.detail.details')}
            aria-expanded={showDetails}
            aria-controls="media-details-panel"
            style={{
              background: showDetails ? 'var(--bg-card-hover)' : 'var(--bg-card)',
              border: '1px solid var(--border)',
              color: showDetails ? 'var(--gold)' : 'var(--text-dim)',
              borderRadius: 4,
              padding: '4px 10px',
              fontSize: 14,
              display: 'inline-flex',
              alignItems: 'center',
              gap: 4,
              cursor: 'pointer',
            }}
          >
            <LuInfo size={13} />
            <LuChevronDown
              size={11}
              style={{
                transform: showDetails ? 'rotate(180deg)' : 'none',
                transition: 'transform 0.2s',
              }}
            />
          </button>
        )}
        {/* The discovery entry: you are looking at a piece of art and want it
            framed. Archives and animated tokens have no still image to work
            from, so it is hidden there. */}
        {!token.is_archive && !isVideo && (
          <Link
            to={`/tokens/${tokenId}/editor`}
            title={t('tokenEditor.title')}
            aria-label={t('tokenEditor.title')}
            style={{
              // Matches the version picker and Download button in this toolbar
              // rather than inventing a third button shape for one control.
              background: 'var(--bg-card)',
              border: '1px solid var(--border)',
              color: 'var(--text-dim)',
              borderRadius: 4,
              padding: '4px 10px',
              fontSize: 14,
              display: 'inline-flex',
              alignItems: 'center',
              gap: 5,
              cursor: 'pointer',
            }}
          >
            <LuWand size={13} aria-hidden="true" />
            {!isMobilePhone && t('tokenEditor.title')}
          </Link>
        )}
        <VariantPicker
          item={token}
          detailPath={(id: string) => `/tokens/${id}`}
          resourceType="token"
          compact
        />
        <DownloadVersionButton type="tokens" id={tokenId!} item={token} compact={isMobilePhone} />
        {/* Favourite, campaigns and share links live in the overflow menu, as in
            the book reader, so the toolbar keeps room for the title. */}
        <DetailMoreMenu
          resourceType="token"
          resourceId={tokenId!}
          title={token.filename}
          extraItems={sendItems}
        />
      </div>

      {/* Body */}
      <div
        style={{
          flex: 1,
          overflow: 'hidden',
          display: 'flex',
          flexDirection: isMobilePhone ? 'column' : 'row',
        }}
      >
        {/* Image / archive pane */}
        {isArchive ? (
          <ArchivePlaceholder fileUrl={`/tokens/${tokenId}/file`} filename={token.filename} />
        ) : (
          <div
            ref={imagePane}
            style={{
              flex: 1,
              overflow: 'auto',
              background: 'var(--bg-deep)',
              display: 'flex',
              alignItems: 'flex-start',
              justifyContent: 'center',
              padding: 24,
              // Anchors the overlay prev/next arrows.
              position: 'relative',
            }}
          >
            {isVideo ? (
              <LoopingVideoPane
                collection="tokens"
                id={tokenId!}
                filename={token.filename}
                isMobilePhone={isMobilePhone}
              />
            ) : (
              <img
                src={mediaUrl(`/tokens/${tokenId}/file`)}
                alt={mediaDisplayName(token.filename)}
                style={{
                  maxWidth: '100%',
                  maxHeight: '80vh',
                  borderRadius: 4,
                  boxShadow: '0 4px 24px var(--overlay)',
                  ...imageStyle,
                }}
                draggable={false}
              />
            )}
            <SiblingNavButtons
              hasPrev={hasPrev}
              hasNext={hasNext}
              onPrev={onPrev}
              onNext={onNext}
              prevLabel={t('tokens.detail.previous')}
              nextLabel={t('tokens.detail.next')}
              prevName={hasPrev ? mediaDisplayName(siblings[siblingIdx - 1]?.filename) : undefined}
              nextName={hasNext ? mediaDisplayName(siblings[siblingIdx + 1]?.filename) : undefined}
            />
          </div>
        )}

        {/* Metadata sidebar — always visible on desktop, toggle-controlled on mobile */}
        <div
          id="media-details-panel"
          style={{
            ...(isMobilePhone
              ? {
                  display: showDetails ? 'block' : 'none',
                  width: '100%',
                  borderTop: '1px solid var(--border)',
                  maxHeight: '50vh',
                }
              : { width: 260, flexShrink: 0, borderLeft: '1px solid var(--border)' }),
            background: 'var(--bg-panel)',
            padding: '24px 20px',
            overflowY: 'auto',
          }}
        >
          <h2 style={{ fontSize: 15, marginTop: 0, marginBottom: 20 }}>
            {t('tokens.detail.title')}
          </h2>

          {saveError && (
            <p role="alert" style={{ fontSize: 13, color: 'var(--danger)', margin: '0 0 16px' }}>
              {saveError}
            </p>
          )}

          {canEdit && (
            <div style={{ marginBottom: 20 }}>
              <label
                htmlFor="token-is-explicit"
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 8,
                  cursor: 'pointer',
                  width: 'fit-content',
                }}
              >
                <input
                  id="token-is-explicit"
                  type="checkbox"
                  checked={token.is_explicit || false}
                  onChange={() => void toggleExplicit()}
                  style={{ width: 15, height: 15, cursor: 'pointer', accentColor: 'var(--danger)' }}
                />
                <span style={{ fontSize: 13, color: 'var(--danger)' }}>
                  {t('tokens.detail.explicitContent')}
                </span>
              </label>
            </div>
          )}
          {folder && <MetaRow label={t('tokens.detail.location')} value={folder} />}
          <ShelfLocationRow relativePath={token.relative_path} systemId={token.source_system_id} />
          <MetaRow
            label={t('tokens.detail.fileSize')}
            value={formatSize(token.file_size as number)}
          />
          {token.pixel_width != null && (
            <MetaRow
              label={t('tokens.detail.resolution')}
              value={t('tokens.detail.resolutionValue', {
                width: token.pixel_width,
                height: token.pixel_height,
              })}
            />
          )}

          {/* Folder tags */}
          {folder &&
            (editingFolderTags ? (
              <div style={{ marginTop: 20, paddingTop: 20, borderTop: '1px solid var(--border)' }}>
                <h3
                  style={{
                    margin: '0 0 10px',
                    fontFamily: 'inherit',
                    fontWeight: 400,
                    fontSize: 12,
                    color: 'var(--text-muted)',
                    textTransform: 'uppercase',
                    letterSpacing: '0.06em',
                  }}
                >
                  {t('tokens.detail.folderTags')}
                </h3>
                <InlineTagEditor
                  tags={currentFolderTags}
                  onSave={(tags) => void saveFolderTags(tags)}
                  onCancel={() => setEditingFolderTags(false)}
                  resourceType="token"
                />
              </div>
            ) : (
              <TagSection
                label={t('tokens.detail.folderTags')}
                tags={currentFolderTags}
                canEdit={true}
                onEdit={() => setEditingFolderTags(true)}
                editLabel={t('tokens.detail.editTags')}
                noTagsLabel={t('tokens.detail.noTags')}
              />
            ))}

          {/* Token tags */}
          {editingTokenTags ? (
            <div style={{ marginTop: 20, paddingTop: 20, borderTop: '1px solid var(--border)' }}>
              <h3
                style={{
                  margin: '0 0 10px',
                  fontFamily: 'inherit',
                  fontWeight: 400,
                  fontSize: 12,
                  color: 'var(--text-muted)',
                  textTransform: 'uppercase',
                  letterSpacing: '0.06em',
                }}
              >
                {t('tokens.detail.tokenTags')}
              </h3>
              <InlineTagEditor
                tags={token.tags}
                onSave={(tags) => void saveTokenTags(tags)}
                onCancel={() => setEditingTokenTags(false)}
                resourceType="token"
              />
            </div>
          ) : (
            <TagSection
              label={t('tokens.detail.tokenTags')}
              tags={token.tags}
              canEdit
              onEdit={() => setEditingTokenTags(true)}
              editLabel={t('tokens.detail.editTags')}
              noTagsLabel={t('tokens.detail.noTags')}
            />
          )}
        </div>
      </div>
    </div>
  )
}
