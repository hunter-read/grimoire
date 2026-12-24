import { useState, useEffect, useRef, useCallback } from 'react'
import { Link, useParams, useNavigate, useLocation } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { LuArrowLeft, LuInfo, LuChevronDown, LuGrid3X3 } from 'react-icons/lu'
import useImageGestures from '../../hooks/useImageGestures'
import useImagePrefetch from '../../hooks/useImagePrefetch'
import useSiblingNavigation from '../../hooks/useSiblingNavigation'
import api, { mediaUrl } from '../../api'
import { useAuth } from '../../context/AuthContext'
import type { Schema } from '../../api'
import PageLoader from '../PageLoader'
import LoadError from '../LoadError'
import useCancellableFetch from '../../hooks/useCancellableFetch'
import useAsyncAction from '../../hooks/useAsyncAction'
import { formatSize } from '../../utils'
import InlineTagEditor from './InlineTagEditor'
import MapPdfViewer from './MapPdfViewer'
import MapImagePane from './MapImagePane'
import LoopingVideoPane from '../media/LoopingVideoPane'
import MapVttPane from './MapVttPane'
import MapGridEditor from './MapGridEditor'
import ArchivePlaceholder from '../media/ArchivePlaceholder'
import SiblingNavButtons from '../media/SiblingNavButtons'
import SiblingPosition from '../media/SiblingPosition'
import { isArchiveMedia } from '../../constants'
import VariantPicker from '../VariantPicker'
import EditVttButton from './vtt/EditVttButton'
import { canExportOtfbm, canExportUvtt } from './vtt/editTargets'
import DetailMoreMenu from '../media/DetailMoreMenu'
import useSendMenuItems from '../connectors/useSendMenuItems'
import OtfbmExportModal from './OtfbmExportModal'
import DownloadVersionButton from '../DownloadVersionButton'
import MetaRow from '../MetaRow'
import ShelfLocationRow from '../media/ShelfLocationRow'
import { getFolderPath } from '../media/mediaConfig'
import TagSection from '../TagSection'
import useIsMobile from '../../hooks/useIsMobile'
import usePageTitle from '../../hooks/usePageTitle'
import { mediaDisplayName } from '../../utils/mediaDisplayName'

type MapDetail = Schema<'MapDetailResponse'>
type VttData = Schema<'VttDataResponse'>

export default function MapDetailView() {
  // The route always carries the id.
  const { mapId } = useParams() as { mapId: string }
  const navigate = useNavigate()
  const location = useLocation()
  // Return to wherever the map was opened from (a campaign resource row passes
  // `state.from`). Guests have no /maps browse route, so a hardcoded '/maps'
  // would bounce them off the catch-all back to the campaign list (issue #361).
  const backPathRef = useRef(location.state?.from ?? null)
  // Going back is a *return* to the gallery, so it restores the filters the user
  // had rather than re-applying their saved default over them.
  const backPath = backPathRef.current || '/maps'
  const { t } = useTranslation()
  const isMobilePhone = useIsMobile(640)
  const role = useAuth()?.user?.role
  const canEdit = role === 'admin' || role === 'gm'
  // Only the response for the item on screen lands, and a failure shows instead
  // of a spinner that never ends.
  const {
    data: map,
    setData: setMap,
    error: loadError,
    reload,
  } = useCancellableFetch<MapDetail>(`/maps/${mapId}`)
  const [editingMapTags, setEditingMapTags] = useState(false)
  const [editingFolderTags, setEditingFolderTags] = useState(false)
  const [showDetails, setShowDetails] = useState(false)
  const [editingGrid, setEditingGrid] = useState(false)
  const [vttData, setVttData] = useState<VttData | null>(null)
  const imagePane = useRef<HTMLDivElement>(null)
  // A tag save that fails keeps the editor open and says so, rather than
  // dropping the change without a word.
  const tagSave = useAsyncAction()

  const mapDetailPath = useCallback((id: string) => `/maps/${id}`, [])
  const {
    siblings,
    index: siblingIdx,
    hasPrev,
    hasNext,
    onPrev,
    onNext,
  } = useSiblingNavigation<Schema<'MapOut'>>({
    item: map,
    id: mapId,
    listUrl: '/maps',
    listKey: 'maps',
    detailPath: mapDetailPath,
    navigate,
    get: api.get,
  })

  // On a PDF of several pages the arrow keys turn those, in MapPdfViewer.
  const turnsPages = !!map?.is_pdf && (map.page_count || 1) > 1
  const { imageStyle } = useImageGestures({
    onNext: turnsPages ? null : onNext,
    onPrev: turnsPages ? null : onPrev,
    containerRef: imagePane,
    resetKey: mapId,
  })

  // Warm the cache for neighbouring maps so prev/next feels instant. Prefetch
  // the downscaled preview, not the original — pulling neighbouring 50MB files
  // in the background competed for bandwidth with the map being viewed, which
  // made the thing the user actually asked for slower.
  const mapPreviewUrl = useCallback((m: Schema<'MapOut'>) => {
    if (m.is_archive) return null
    const ext = (m.filename || '').toLowerCase()
    // Videos stream on demand and VTT images come from their own endpoint;
    // neither is worth pulling ahead of time.
    if (/\.(webm|mp4|uvtt|dd2vtt)$/.test(ext)) return null
    return mediaUrl(`/maps/${m.id}/page/1`, { width: 2000 })
  }, [])
  useImagePrefetch(siblings, siblingIdx, mapPreviewUrl)
  usePageTitle(map?.filename ?? null)

  useEffect(() => {
    setVttData(null)
  }, [mapId])

  const sendItems = useSendMenuItems(mapId ? { kind: 'map', id: mapId } : null, map?.filename ?? '')

  if (loadError) return <LoadError notFound={loadError.notFound} onRetry={reload} />

  if (!map) return <PageLoader variant="map" />

  // The gallery folder: a book shelf's whole path for an item read from one.
  const folder = getFolderPath(map).split('/').join(' / ') || null

  const currentFolderTags = map.folder_tags ?? []
  const isArchive = isArchiveMedia(map)
  const isPdf = !!map.is_pdf
  const isVideo = map.media_kind === 'video'
  const isVtt = map.media_kind === 'vtt'

  const saveMapTags = (tags: string[]) =>
    tagSave.run(async () => {
      await api.patch(`/maps/${mapId}`, { tags })
      setMap((m) => (m && m.id === mapId ? { ...m, tags } : m))
    })

  const saveFolderTags = (tags: string[]) =>
    tagSave.run(async () => {
      await api.patch('/map-folders', { path: map.folder_path, tags })
      setMap((m) => (m && m.folder_path === map.folder_path ? { ...m, folder_tags: tags } : m))
    })

  const gridSourceLabel: Record<string, string> = {
    filename: t('maps.detail.gridSourceFilename'),
    dpi: t('maps.detail.gridSourceDpi'),
    computed: t('maps.detail.gridSourceComputed'),
    manual: t('maps.detail.gridSourceManual'),
  }

  // Re-fetch after a grid edit rather than patching state locally: the detail
  // payload's `grid` is derived server-side from the override, so the response
  // is the only place the resolved grid actually exists.
  const reloadMap = async () => {
    setMap((await api.get(`/maps/${mapId}`)) as MapDetail)
    setEditingGrid(false)
  }

  // Only raster maps can be exported: a PDF, video or archive has no single
  // image to embed, and a .uvtt is already in the target format.
  const isRasterMap = !isPdf && !isVideo && !isVtt && !isArchive

  // Whether a .uvtt can be built for this map. The rule lives beside the
  // editor's own target rules so the button and the download menu cannot drift
  // apart — see `vtt/editTargets`. The grid editor stays available either way:
  // correcting the grid is worth doing for its own sake, not only for export.
  const exportable = canExportUvtt(map)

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
          aria-label={t('maps.detail.back')}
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
          {map.filename}
        </h1>
        <SiblingPosition
          index={siblingIdx}
          total={siblings.length}
          label={t('maps.detail.position', {
            current: siblingIdx + 1,
            total: siblings.length,
          })}
        />
        {isMobilePhone && (
          <button
            onClick={() => setShowDetails((v) => !v)}
            title={t('maps.detail.details')}
            aria-label={t('maps.detail.details')}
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
        <VariantPicker
          item={map}
          detailPath={(id: string) => `/maps/${id}`}
          resourceType="map"
          compact
        />
        {/* The VTT editor authors walls, doors and lights (issues #126/#127).
            A .uvtt opens on the geometry it already carries; a map paired with
            one offers the choice, since only the user knows which they mean.
            Nothing saved here touches the file on disk. */}
        {canEdit && <EditVttButton map={map} compact={isMobilePhone} />}
        <DownloadVersionButton
          type="maps"
          id={mapId}
          item={map}
          compact={isMobilePhone}
          extraItems={
            exportable
              ? [
                  {
                    key: 'uvtt',
                    label: t('maps.detail.downloadUvtt'),
                    sublabel: t('maps.detail.downloadUvttHint'),
                    href: mediaUrl(`/maps/${mapId}/export.uvtt`),
                  },
                ]
              : []
          }
        />
        {/* Everything reached for less often - favourite, campaigns, share
            links and the OTFBM setup - lives in the overflow menu, as in the
            book reader, so the toolbar keeps room for the title. */}
        <DetailMoreMenu
          resourceType="map"
          resourceId={mapId}
          title={map.filename}
          extraItems={[
            // OTFBM is a share link to the resized background (issue #551),
            // so it is offered with the other sharing entries.
            ...(canExportOtfbm(map)
              ? [
                  {
                    key: 'otfbm',
                    label: t('maps.otfbm.menuLabel'),
                    icon: <LuGrid3X3 size={15} aria-hidden="true" />,
                    requiresShare: true,
                    render: (onClose: () => void) => (
                      <OtfbmExportModal mapId={mapId} filename={map.filename} onClose={onClose} />
                    ),
                  },
                ]
              : []),
            // "Send to <service>" for each connector add-on that takes maps.
            ...sendItems,
          ]}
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
        {/* Image / PDF / archive pane */}
        {isArchive ? (
          <ArchivePlaceholder fileUrl={`/maps/${mapId}/file`} filename={map.filename} />
        ) : isPdf ? (
          <div style={{ flex: 1, minWidth: 0, display: 'flex' }}>
            <MapPdfViewer
              mapId={mapId}
              filename={map.filename}
              relativePath={map.relative_path}
              totalPages={map.page_count || 1}
              isMobilePhone={isMobilePhone}
            />
          </div>
        ) : (
          <div
            ref={imagePane}
            style={{
              position: 'relative',
              flex: 1,
              overflow: 'auto',
              background: 'var(--bg-deep)',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              padding: 24,
            }}
          >
            {isVideo ? (
              <LoopingVideoPane
                collection="maps"
                id={mapId}
                filename={map.filename}
                isMobilePhone={isMobilePhone}
              />
            ) : isVtt ? (
              <MapVttPane
                mapId={mapId}
                filename={map.filename}
                isMobilePhone={isMobilePhone}
                onData={setVttData}
              />
            ) : (
              <MapImagePane
                mapId={mapId}
                filename={map.filename}
                hasThumbnail={map.has_thumbnail}
                imageStyle={imageStyle}
                isMobilePhone={isMobilePhone}
              />
            )}
            <SiblingNavButtons
              hasPrev={hasPrev}
              hasNext={hasNext}
              onPrev={onPrev}
              onNext={onNext}
              prevLabel={t('maps.detail.previous')}
              nextLabel={t('maps.detail.next')}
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
              : { width: 280, flexShrink: 0, borderLeft: '1px solid var(--border)' }),
            background: 'var(--bg-panel)',
            padding: '24px 20px',
            overflowY: 'auto',
          }}
        >
          <h2 style={{ fontSize: 15, marginTop: 0, marginBottom: 20 }}>{t('maps.detail.title')}</h2>

          {folder && <MetaRow label={t('maps.detail.location')} value={folder} />}
          <ShelfLocationRow relativePath={map.relative_path} systemId={map.source_system_id} />
          <MetaRow label={t('maps.detail.fileSize')} value={formatSize(map.file_size as number)} />
          {map.pixel_width != null && (
            <MetaRow
              label={t('maps.detail.resolution')}
              value={t('maps.detail.resolutionValue', {
                width: map.pixel_width,
                height: map.pixel_height,
              })}
            />
          )}
          {map.dpi != null && <MetaRow label={t('maps.detail.dpi')} value={String(map.dpi)} />}
          {map.map_type && <MetaRow label={t('maps.detail.type')} value={map.map_type} />}

          {/* Universal VTT feature data — grid resolution plus the wall/portal/
              light counts that make the file useful in a VTT. */}
          {isVtt && vttData && (
            <div style={{ marginTop: 20, paddingTop: 20, borderTop: '1px solid var(--border)' }}>
              <h3
                style={{
                  margin: '0 0 12px',
                  fontFamily: 'inherit',
                  fontWeight: 400,
                  fontSize: 12,
                  color: 'var(--text-muted)',
                  textTransform: 'uppercase',
                  letterSpacing: '0.06em',
                }}
              >
                {t('maps.detail.vttTitle')}
              </h3>
              {vttData.grid_width != null && vttData.grid_height != null && (
                <MetaRow
                  label={t('maps.detail.gridDimensions')}
                  value={t('maps.detail.gridDimensionsValue', {
                    width: vttData.grid_width,
                    height: vttData.grid_height,
                  })}
                />
              )}
              {vttData.pixels_per_grid != null && (
                <MetaRow
                  label={t('maps.detail.gridCellSize')}
                  value={t('maps.detail.gridCellSizeValue', { px: vttData.pixels_per_grid })}
                />
              )}
              <MetaRow
                label={t('maps.detail.vttWalls')}
                value={String(vttData.wall_count! + vttData.object_wall_count!)}
              />
              <MetaRow label={t('maps.detail.vttPortals')} value={String(vttData.portal_count)} />
              <MetaRow label={t('maps.detail.vttLights')} value={String(vttData.light_count)} />
            </div>
          )}

          {/* Grid — editable so a wrong detection can be corrected before the
              map is exported to .uvtt (issue #125). Shown for any raster map,
              including one where nothing could be detected. */}
          {(map.grid || isRasterMap) && (
            <div style={{ marginTop: 20, paddingTop: 20, borderTop: '1px solid var(--border)' }}>
              <div
                style={{
                  display: 'flex',
                  justifyContent: 'space-between',
                  alignItems: 'baseline',
                  marginBottom: 12,
                }}
              >
                <h3
                  style={{
                    margin: 0,
                    fontFamily: 'inherit',
                    fontWeight: 400,
                    fontSize: 12,
                    color: 'var(--text-muted)',
                    textTransform: 'uppercase',
                    letterSpacing: '0.06em',
                  }}
                >
                  {t('maps.detail.grid')}
                </h3>
                {canEdit && !editingGrid && isRasterMap && (
                  <button
                    type="button"
                    data-testid="open-grid-editor"
                    onClick={() => setEditingGrid(true)}
                    aria-label={t('a11y.mediaDetail.editNamed', { name: t('maps.detail.grid') })}
                    style={{
                      background: 'none',
                      border: 'none',
                      padding: 0,
                      fontSize: 12,
                      color: 'var(--gold)',
                      cursor: 'pointer',
                    }}
                  >
                    {t('maps.detail.editTags')}
                  </button>
                )}
              </div>
              {editingGrid ? (
                <MapGridEditor
                  map={map}
                  onSaved={reloadMap}
                  onCancel={() => setEditingGrid(false)}
                />
              ) : map.grid ? (
                <>
                  <MetaRow
                    label={t('maps.detail.gridDimensions')}
                    value={t('maps.detail.gridDimensionsValue', {
                      width: map.grid.width,
                      height: map.grid.height,
                    })}
                  />
                  {map.grid.cell_px != null && (
                    <MetaRow
                      label={t('maps.detail.gridCellSize')}
                      value={t('maps.detail.gridCellSizeValue', { px: map.grid.cell_px })}
                    />
                  )}
                  <div style={{ fontSize: 12, color: 'var(--text-muted)', fontStyle: 'italic' }}>
                    {gridSourceLabel[map.grid.source] ?? map.grid.source}
                  </div>
                </>
              ) : (
                <div style={{ fontSize: 13, color: 'var(--text-muted)' }}>
                  {t('maps.detail.gridUnknown')}
                </div>
              )}
            </div>
          )}

          {tagSave.error && (
            <p role="alert" style={{ margin: '12px 0 0', fontSize: 13, color: 'var(--danger)' }}>
              {tagSave.error}
            </p>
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
                  {t('maps.detail.folderTags')}
                </h3>
                <InlineTagEditor
                  tags={currentFolderTags}
                  onSave={saveFolderTags}
                  onCancel={() => setEditingFolderTags(false)}
                  resourceType="map"
                />
              </div>
            ) : (
              <TagSection
                label={t('maps.detail.folderTags')}
                tags={currentFolderTags}
                canEdit={canEdit}
                onEdit={() => setEditingFolderTags(true)}
                editLabel={t('maps.detail.editTags')}
                noTagsLabel={t('maps.detail.noTags')}
              />
            ))}

          {/* Map tags */}
          {editingMapTags ? (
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
                {t('maps.detail.mapTags')}
              </h3>
              <InlineTagEditor
                tags={map.tags}
                onSave={saveMapTags}
                onCancel={() => setEditingMapTags(false)}
                resourceType="map"
              />
            </div>
          ) : (
            <TagSection
              label={t('maps.detail.mapTags')}
              tags={map.tags}
              canEdit={canEdit}
              onEdit={() => setEditingMapTags(true)}
              editLabel={t('maps.detail.editTags')}
              noTagsLabel={t('maps.detail.noTags')}
            />
          )}
        </div>
      </div>
    </div>
  )
}
