import { useTranslation } from 'react-i18next'
import { mediaUrl } from '../../api'
import Spinner from '../Spinner'
import { PAGE_SPINNER_SIZE } from '../spinnerVariants'
import useMediaLoadState from '../../hooks/useMediaLoadState'
import { mediaDisplayName } from '../../utils/mediaDisplayName'

interface LoopingVideoPaneProps {
  /** Which gallery the item belongs to: its file is served from `/<collection>/<id>/file`. */
  collection: 'maps' | 'tokens'
  id: string
  filename: string
  isMobilePhone?: boolean
}

/**
 * Player pane for animated battlemaps and animated tokens (.webm/.mp4).
 *
 * Publishers like CzePeku ship looping video variants alongside the stills, and
 * VTT token packs ship animated tokens, so these behave like a picture, not like
 * a movie: they loop, start muted (many carry no audio at all, and an
 * autoplaying soundtrack at the table is unwelcome), and autoplay - muted
 * autoplay is what browsers allow without a user gesture. Controls stay on so
 * the GM can pause or scrub.
 */
export default function LoopingVideoPane({
  collection,
  id,
  filename,
  isMobilePhone,
}: LoopingVideoPaneProps) {
  const { t } = useTranslation()
  const { loaded: ready, failed, onLoad, onError } = useMediaLoadState(id)
  const isToken = collection === 'tokens'

  return (
    <>
      {!ready && !failed && (
        <div
          aria-live="polite"
          style={{
            position: 'absolute',
            zIndex: 3,
            display: 'flex',
            flexDirection: 'column',
            alignItems: 'center',
            gap: 10,
          }}
        >
          <Spinner size={PAGE_SPINNER_SIZE} variant={isToken ? 'token' : 'map'} />
          <span style={{ fontSize: 12, color: 'var(--text-muted)' }}>
            {isToken ? t('tokens.detail.loading') : t('maps.detail.loading')}
          </span>
        </div>
      )}
      {failed ? (
        <p role="alert" style={{ color: 'var(--text-muted)' }}>
          {isToken ? t('tokens.detail.videoFailed') : t('maps.detail.videoFailed')}
        </p>
      ) : (
        <video
          key={id}
          src={mediaUrl(`/${collection}/${id}/file`)}
          aria-label={mediaDisplayName(filename)}
          controls
          loop
          muted
          // An animated map or token loops forever; under reduced motion it
          // waits for play. The native controls pause it either way.
          autoPlay={!prefersReducedMotion()}
          playsInline
          preload="metadata"
          onLoadedData={onLoad}
          onError={onError}
          style={{
            maxWidth: '100%',
            // A token sits in a padded pane, sized like a still token's image.
            maxHeight: isMobilePhone ? undefined : isToken ? '80vh' : 'calc(100vh - 60px)',
            borderRadius: 4,
            boxShadow: '0 4px 24px var(--overlay)',
            opacity: ready ? 1 : 0,
            transition: 'opacity 0.15s ease-in',
          }}
        />
      )}
    </>
  )
}

function prefersReducedMotion(): boolean {
  return (
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  )
}
