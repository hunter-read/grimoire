import type { Dispatch, SetStateAction } from 'react'
import { Link } from 'react-router-dom'
import { useTranslation } from 'react-i18next'
import { LuArrowLeft, LuMapPin } from 'react-icons/lu'
import { campaigns, type Schema } from '../../../api'
import { draftKey, hasDraft } from '../../../utils/noteDrafts'
import WikiMarkdown from '../WikiMarkdown'
import DraftNotice from '../DraftNotice'
import WikiMapView from '../wikiMap/WikiMapView'
import { reportError } from './wikiViewHelpers'
import type { LoadList } from './useWikiPageList'

type WikiPage = Schema<'WikiPageListItem'>
type WikiPageDetail = Schema<'WikiPageDetailOut'>

interface WikiPageContentProps {
  campaignId: string
  isOwner: boolean
  isGroup: boolean
  userId: string | undefined
  page: WikiPageDetail
  setPage: Dispatch<SetStateAction<WikiPageDetail | null>>
  pages: WikiPage[]
  noteHref: (id: string) => string
  loadList: LoadList
  openPage: (target: { id: string } | null, heading?: string | null) => void
  onEdit: () => void
}

/**
 * The open note below its header: the unsaved-draft notice, the map of a map
 * page, the rendered body, and the pages that link here.
 */
export default function WikiPageContent({
  campaignId,
  isOwner,
  isGroup,
  userId,
  page,
  setPage,
  pages,
  noteHref,
  loadList,
  openPage,
  onEdit,
}: WikiPageContentProps) {
  const { t } = useTranslation()
  return (
    <>
      {page.can_edit && hasDraft(draftKey(userId, campaignId, page.id)) && (
        <DraftNotice message={t('wiki.draft.thisPage')} onReview={onEdit} />
      )}

      {page.page_type === 'map' && (
        <WikiMapView
          // What is being painted or placed belongs to this page's map only.
          key={page.id}
          campaignId={campaignId}
          page={page}
          pages={pages}
          isGm={isOwner}
          isGroup={isGroup}
          noteHref={noteHref}
          onPageChanged={() => {
            campaigns
              .getWikiPage(campaignId, page.id)
              .then((loaded) => setPage((shown) => (shown?.id === loaded.id ? loaded : shown)))
              .catch(reportError)
          }}
          onPagesChanged={() => loadList(page.id)}
        />
      )}

      {/* A map page's text is its description, and may be empty. */}
      {(page.page_type !== 'map' || !!page.body?.trim()) && (
        <div
          style={{
            background: 'var(--bg-card)',
            border: '1px solid var(--border)',
            borderRadius: 12,
            padding: '20px 24px',
          }}
        >
          <WikiMarkdown
            // Below the campaign's h1 and this note's h2.
            headingLevelOffset={2}
            body={page.body}
            campaignId={campaignId}
            pages={pages}
            currentPageId={page.id}
            onOpenPage={openPage}
          />
        </div>
      )}

      {page.backlinks?.length > 0 && (
        <div style={{ marginTop: 16 }}>
          <h3
            style={{
              fontSize: 12,
              fontFamily: 'inherit',
              textTransform: 'uppercase',
              letterSpacing: '0.06em',
              color: 'var(--text-muted)',
              fontWeight: 600,
              margin: '0 0 8px',
              display: 'flex',
              alignItems: 'center',
              gap: 6,
            }}
          >
            <LuArrowLeft size={13} /> {t('wiki.backlinks')}
          </h3>
          <ul
            role="list"
            style={{
              display: 'flex',
              flexWrap: 'wrap',
              gap: 8,
              listStyle: 'none',
              margin: 0,
              padding: 0,
            }}
          >
            {page.backlinks.map((b) => (
              <li key={b.id}>
                <Link
                  to={noteHref(b.id)}
                  replace
                  // A pin on this map page is (one of) its links here.
                  aria-label={b.via_pin ? t('wikiMap.pinnedOn', { title: b.title }) : undefined}
                  style={{
                    display: 'inline-flex',
                    alignItems: 'center',
                    gap: 5,
                    padding: '5px 10px',
                    background: 'var(--bg-deep)',
                    border: '1px solid var(--border)',
                    borderRadius: 16,
                    color: 'var(--text-dim)',
                    cursor: 'pointer',
                    fontSize: 12,
                    textDecoration: 'none',
                  }}
                >
                  {b.via_pin && <LuMapPin size={12} aria-hidden="true" />}
                  {b.via_pin ? t('wikiMap.pinnedOn', { title: b.title }) : b.title}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </>
  )
}
