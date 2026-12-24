import {
  useState,
  useRef,
  useCallback,
  useEffect,
  useId,
  useMemo,
  type KeyboardEvent,
  type RefObject,
} from 'react'
import { useTranslation } from 'react-i18next'
import {
  LuLink2,
  LuBookOpen,
  LuEye,
  LuCrown,
  LuEyeOff,
  LuFileText,
  LuMap,
  LuBold,
  LuItalic,
  LuStrikethrough,
  LuHeading,
  LuList,
  LuQuote,
} from 'react-icons/lu'
import { campaigns, type Schema } from '../../api'
import WikiMarkdown from './WikiMarkdown'
import GrimoireEmbedPicker from './GrimoireEmbedPicker'
import IconPicker from './IconPicker'
import WikiLinkAutocomplete, { findActiveLinkQuery, linkOptionId } from './WikiLinkAutocomplete'
import ShareAccessTable from './ShareAccessTable'
import MapPicker from './wikiMap/MapPicker'
import MapPreview from './wikiMap/MapPreview'
import { choiceToMap, mapImageUrl, type MapChoice } from './wikiMap/mapPages'
import SaveStatus from './SaveStatus'
import { pageFields, type PageFields } from './pageFields'
import useLeaveGuard, { type LeaveGuard } from './useLeaveGuard'
import usePageSaver, { type FoundDraft, type StoredPage } from './usePageSaver'
import { buildTitleTrie, type TitlePage, type TrieEntry } from './wikiLinkTarget'
import { caretCoordinates } from './caretPosition'
import useFillViewport from './useFillViewport'
import { ALL_GMS_TAG } from './wikiSecrets'
import { useAuth } from '../../context/AuthContext'
import useIsMobile from '../../hooks/useIsMobile'
import {
  descendantIds,
  toolbarControl,
  toolbarGroup,
  iconBtn,
  toolbarBtn,
  toolbarBtnActive,
  paneLabel,
  ghostBtn,
  goldBtn,
  visLabelKey,
  visOptions,
} from './wikiShared'

type WikiPageDetail = Schema<'WikiPageDetailOut'>

/** The open [[ query, and where to draw its dropdown. */
interface LinkSuggest {
  query: string
  start: number
  end: number
  top: number
  left: number
}

export interface PageEditorProps {
  campaign: Schema<'CampaignOut'>
  isOwner: boolean
  // A template draft has no `id`, which is what makes this create a page.
  page: Partial<WikiPageDetail> | null
  allPages: Schema<'WikiPageListItem'>[]
  /** The page as saved elsewhere since this editor opened, if it was. */
  newer?: WikiPageDetail | null
  defaultParentId?: string
  /** A new page's type: "map" for New map page (issue #578). */
  defaultPageType?: string
  /** An unsaved edit to open with, found in the browser. */
  restored?: FoundDraft | null
  onSaved: (saved: { id: string }) => void
  /** Saved without closing: an autosave, or Ctrl+S. */
  onStored?: (stored: StoredPage) => void
  /** Closed without saving. Names the page if it was autosaved and is now gone. */
  onCancel: (deletedId: string | null) => void
  /** Filled in so the parent can ask before closing the editor itself. */
  leaveGuard?: RefObject<LeaveGuard | null>
}

/** Full create/edit form for a wiki page: metadata, markdown toolbar, live preview. */
export default function PageEditor({
  campaign,
  isOwner,
  page,
  allPages,
  newer = null,
  defaultParentId,
  defaultPageType = 'note',
  restored = null,
  onSaved,
  onStored,
  onCancel,
  leaveGuard,
}: PageEditorProps) {
  const { t } = useTranslation()
  const viewerId = useAuth()?.user?.id
  const isNew = !page?.id
  const [initial] = useState<PageFields>(
    () => restored?.fields ?? pageFields(page, defaultParentId)
  )
  const [title, setTitle] = useState(initial.title)
  // The title is being typed. Saving it renames the page in every note that
  // links to it, so that waits until the field is left.
  const [titling, setTitling] = useState(false)
  const [body, setBody] = useState(initial.body)
  const [visibility, setVisibility] = useState(initial.visibility)
  const [sharedIds, setSharedIds] = useState<string[]>(initial.sharedIds)
  const [writeIds, setWriteIds] = useState<string[]>(initial.writeIds)
  const [parentId, setParentId] = useState(initial.parentId)
  const [icon, setIcon] = useState(initial.icon)
  const [iconColor, setIconColor] = useState(initial.iconColor)
  // A page's type is set when it is made - from New map page, or a template's
  // defaults - and kept from then on.
  const pageType = restored?.pageType ?? (page?.page_type || defaultPageType)
  const isMap = pageType === 'map'
  // A new map page's picture, chosen here. An existing page changes its map
  // from the page itself (Replace map), so the editor leaves it alone.
  const [mapChoice, setMapChoice] = useState<MapChoice | null>(initial.map)
  const [mapChoiceName, setMapChoiceName] = useState(initial.mapName)
  const [pickingMap, setPickingMap] = useState(false)
  // The map drawn above the text: the one just picked, else the page's own.
  const previewMap = mapChoice ? choiceToMap(mapChoice, mapChoiceName) : page?.map
  const previewSrc = isMap ? mapImageUrl(campaign.id, previewMap, page?.id) : null

  const fields = useMemo<PageFields>(
    () => ({
      title,
      body,
      icon,
      iconColor,
      map: mapChoice,
      mapName: mapChoiceName,
      visibility,
      parentId,
      sharedIds,
      writeIds,
    }),
    [
      title,
      body,
      icon,
      iconColor,
      mapChoice,
      mapChoiceName,
      visibility,
      parentId,
      sharedIds,
      writeIds,
    ]
  )
  const saver = usePageSaver({
    campaign,
    page,
    restoredKey: restored?.key,
    defaultParentId,
    pageType,
    fields,
    allPages,
    held: titling,
    newer,
    onStored,
  })
  useLeaveGuard({
    dirty: saver.dirty,
    ask: saver.dirty && !saver.savesItself,
    message: t('wiki.leaveConfirm'),
    guardRef: leaveGuard,
  })

  // Pages eligible as a parent: every page except this one and its descendants.
  const excluded = saver.pageId ? descendantIds(saver.pageId, allPages) : new Set<string>()
  const parentOptions = allPages
    .filter((p) => !excluded.has(p.id))
    .sort((a, b) => (a.title || '').localeCompare(b.title || ''))
  const [saving, setSaving] = useState(false)
  const [showEmbedPicker, setShowEmbedPicker] = useState(false)
  const [showPreview, setShowPreview] = useState(false)
  const bodyRef = useRef<HTMLTextAreaElement>(null)

  // Fill the viewport so a long note doesn't push Save/Cancel off-screen (#293).
  // On phones the editor already owns the whole screen and the on-screen
  // keyboard shrinks the visual viewport, so it keeps the natural page flow.
  const isMobile = useIsMobile()
  const rootRef = useRef<HTMLDivElement>(null)
  const fillHeight = useFillViewport(rootRef, { enabled: !isMobile })

  // --- [[link]] autocomplete (issue #196) ---
  // Titles come from the dedicated endpoint rather than `allPages` because they
  // carry each page's headings and an `ambiguous` flag, which drive heading
  // completions and the `:id-` disambiguator respectively.
  const [linkTargets, setLinkTargets] = useState<TitlePage[]>([])
  const [suggest, setSuggest] = useState<LinkSuggest | null>(null) // { query, start, end, top, left }
  const [suggestIndex, setSuggestIndex] = useState(0)

  useEffect(() => {
    let cancelled = false
    // A failed (or unavailable) lookup just means no completions — the editor
    // stays fully usable, so this never surfaces an error to the user.
    Promise.resolve()
      .then(() => campaigns.wikiTitles?.(campaign.id))
      .then((list) => {
        if (!cancelled) setLinkTargets(list || [])
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [campaign.id])

  // Trie over titles + headings, rebuilt only when the page set changes; lookup
  // then costs what the user typed rather than what the campaign holds.
  const linkTrie = useMemo(() => buildTitleTrie(linkTargets), [linkTargets])
  const suggestMatches = useMemo(
    () => (suggest ? linkTrie.search(suggest.query, 8) : []),
    [linkTrie, suggest]
  )
  const suggestListId = useId()
  const suggestOpen = !!suggest && suggestMatches.length > 0

  const closeSuggest = useCallback(() => setSuggest(null), [])

  // Re-evaluate whether the caret sits inside an open "[[" after any edit or
  // cursor move, and position the dropdown under it.
  const refreshSuggest = useCallback((ta: HTMLTextAreaElement | null) => {
    if (!ta) return
    const active = findActiveLinkQuery(ta.value, ta.selectionStart ?? 0)
    if (!active) {
      setSuggest(null)
      return
    }
    const coords = caretCoordinates(ta, active.start)
    setSuggest({
      ...active,
      // Without real layout (jsdom, or a browser that can't measure), fall back
      // to a spot just under the field rather than pinning the popup at 0,0.
      top: coords ? coords.top : 24,
      left: coords ? coords.left : 8,
    })
    setSuggestIndex(0)
  }, [])

  // Replace the "[[query" span with the chosen target and close the link.
  const acceptSuggestion = useCallback(
    (match: TrieEntry) => {
      if (!suggest) return
      const ta = bodyRef.current
      // Reuse a "]]" that's already sitting at the caret rather than adding a
      // second one — the Link page button inserts an empty "[[]]" pair, and
      // editing inside an existing link leaves its closer in place.
      const rest = body.slice(suggest.end)
      const closed = rest.startsWith(']]')
      const insert = `[[${match.target}]]`
      const next = body.slice(0, suggest.start) + insert + (closed ? rest.slice(2) : rest)
      setBody(next)
      setSuggest(null)
      const pos = suggest.start + insert.length
      requestAnimationFrame(() => {
        ta?.focus()
        ta?.setSelectionRange(pos, pos)
      })
    },
    [body, suggest]
  )

  // Arrow/Enter/Tab drive the dropdown while it's open; Escape dismisses it.
  // Everything else falls through to normal typing.
  const onBodyKeyDown = useCallback(
    (e: KeyboardEvent<HTMLTextAreaElement>) => {
      if (!suggest || !suggestMatches.length) return
      if (e.key === 'Escape') {
        e.preventDefault()
        closeSuggest()
      } else if (e.key === 'ArrowDown') {
        e.preventDefault()
        setSuggestIndex((i) => (i + 1) % suggestMatches.length)
      } else if (e.key === 'ArrowUp') {
        e.preventDefault()
        setSuggestIndex((i) => (i - 1 + suggestMatches.length) % suggestMatches.length)
      } else if (e.key === 'Enter' || e.key === 'Tab') {
        e.preventDefault()
        acceptSuggestion(suggestMatches[suggestIndex] || suggestMatches[0])
      }
    },
    [suggest, suggestMatches, suggestIndex, acceptSuggestion, closeSuggest]
  )

  // Classifying (visibility + sharing) belongs to the author - or the GM, on a
  // page whose author is gone - as the server reports; a new page is always
  // yours. Everyone else may still be here editing the body of a public page,
  // with those controls disabled.
  const canClassify = isNew || page?.can_classify !== false
  // A personal campaign has one viewer, so the levels carry no meaning and the
  // controls are hidden outright. The server stores such pages as "gm"
  // (author-only) whatever this form submits.
  const showVisibility = !!campaign.is_gm_campaign
  const severalGms = campaign.gms.length > 1
  // Everyone in the campaign except the page's author is shareable. On a new
  // page the author is the current user.
  const authorId = isNew ? viewerId : page?.created_by_id
  const members = (campaign.members || []).filter((m) => m.user_id !== authorId)

  const insertAtCursor = useCallback(
    (text: string) => {
      const ta = bodyRef.current
      if (!ta) {
        setBody((b) => b + text)
        return
      }
      const start = ta.selectionStart ?? body.length
      const end = ta.selectionEnd ?? body.length
      setBody((b) => b.slice(0, start) + text + b.slice(end))
      requestAnimationFrame(() => {
        ta.focus()
        const pos = start + text.length
        ta.setSelectionRange(pos, pos)
      })
    },
    [body.length]
  )

  // Wrap the current selection in before/after markers (or insert the empty pair
  // and drop the cursor between them when nothing is selected).
  const wrapSelection = useCallback(
    (before: string, after: string) => {
      const ta = bodyRef.current
      if (!ta) {
        setBody((b) => b + before + after)
        return
      }
      const start = ta.selectionStart ?? body.length
      const end = ta.selectionEnd ?? body.length
      const selected = body.slice(start, end)
      setBody((b) => b.slice(0, start) + before + selected + after + b.slice(end))
      requestAnimationFrame(() => {
        ta.focus()
        const pos = start + before.length + selected.length
        ta.setSelectionRange(pos, pos)
      })
    },
    [body]
  )

  // Prefix each line touched by the selection with `marker` (e.g. "# ", "- ",
  // "> "). With nothing selected the current line is prefixed. Toggling off when
  // every touched line already has the marker keeps the buttons idempotent.
  const prefixLines = useCallback(
    (marker: string) => {
      const ta = bodyRef.current
      const start = ta?.selectionStart ?? body.length
      const end = ta?.selectionEnd ?? body.length
      const lineStart = body.lastIndexOf('\n', start - 1) + 1
      let lineEnd = body.indexOf('\n', end)
      if (lineEnd === -1) lineEnd = body.length
      const block = body.slice(lineStart, lineEnd)
      const lines = block.split('\n')
      const allMarked = lines.every((l) => l.startsWith(marker))
      const next = lines.map((l) => (allMarked ? l.slice(marker.length) : marker + l)).join('\n')
      setBody((b) => b.slice(0, lineStart) + next + b.slice(lineEnd))
      requestAnimationFrame(() => {
        ta?.focus()
        ta?.setSelectionRange(lineStart, lineStart + next.length)
      })
    },
    [body]
  )

  const save = async (close: boolean) => {
    setSaving(true)
    try {
      const result = await saver.save()
      if (close && result) {
        onSaved(result)
        return
      }
    } catch {
      // The saver shows what went wrong; the editor stays open on it.
    }
    setSaving(false)
  }

  const cancel = async () => {
    if (saver.changed && !confirm(t('wiki.discardConfirm'))) return
    setSaving(true)
    try {
      onCancel(await saver.discard())
    } catch {
      setSaving(false)
    }
  }

  // Ctrl+S / Cmd+S saves and keeps writing. On the window, so it works wherever
  // focus is and never opens the browser's own Save dialog.
  const saveInPlace = useRef(() => {})
  saveInPlace.current = () => {
    if (!saving) void save(false)
  }
  useEffect(() => {
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.shiftKey || e.altKey || e.key.toLowerCase() !== 's') return
      e.preventDefault()
      saveInPlace.current()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  return (
    <div
      ref={rootRef}
      style={{
        display: 'flex',
        flexDirection: 'column',
        gap: 14,
        height: fillHeight ?? undefined,
        minHeight: 0,
      }}
    >
      {/* The editor replaces the note and its title, so it names itself for
          heading navigation. */}
      <h2 className="sr-only">
        {isNew
          ? t('wiki.newPage')
          : t('a11y.campaignNotes.editingTitle', { title: page?.title || '' })}
      </h2>
      <div style={{ display: 'flex', gap: 8, alignItems: 'stretch', flexShrink: 0 }}>
        <IconPicker
          value={icon}
          onChange={setIcon}
          color={iconColor}
          onColorChange={setIconColor}
          fallback={
            isMap ? (
              <LuMap size={16} aria-hidden="true" />
            ) : (
              <LuFileText size={16} aria-hidden="true" />
            )
          }
          ariaLabel={t('wiki.iconLabel')}
        />
        <input
          aria-label={t('wiki.titleLabel')}
          value={title}
          onChange={(e) => {
            setTitle(e.target.value)
            setTitling(true)
          }}
          onBlur={() => setTitling(false)}
          placeholder={t('wiki.titlePlaceholder')}
          maxLength={255}
          autoFocus
          style={{
            flex: 1,
            fontSize: 20,
            fontWeight: 700,
            background: 'var(--bg-deep)',
            border: '1px solid var(--border-control)',
            borderRadius: 8,
            color: 'var(--text)',
            padding: '8px 12px',
            minWidth: 0,
          }}
        />
      </div>

      {/* A new map page picks its map here; an existing one replaces it from
          the page, where its pins are. Either way the map is shown above the
          text, so its description is written looking at it. */}
      {isNew && isMap && (
        <div
          style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', flexShrink: 0 }}
        >
          <LuMap size={15} aria-hidden="true" style={{ color: 'var(--type-map)' }} />
          <span style={{ fontSize: 13, color: mapChoice ? 'var(--text)' : 'var(--text-muted)' }}>
            {mapChoice ? mapChoiceName : t('wikiMap.noMapYet')}
          </span>
          <button type="button" onClick={() => setPickingMap(true)} style={ghostBtn}>
            {mapChoice ? t('wikiMap.replaceMap') : t('wikiMap.chooseMap')}
          </button>
        </div>
      )}
      {previewSrc && <MapPreview src={previewSrc} name={previewMap?.name} />}
      {pickingMap && (
        <MapPicker
          campaignId={campaign.id}
          isOwner={isOwner}
          pageVisibility={visibility}
          onPick={(choice, name) => {
            setMapChoice(choice)
            setMapChoiceName(name)
            setPickingMap(false)
          }}
          onClose={() => setPickingMap(false)}
        />
      )}

      {/* Toolbar */}
      <div
        style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', flexShrink: 0 }}
      >
        {/* Worded for whoever is writing (see visLabelKey). Disabled on someone else's page — a contributor
            edits the text, the author decides who sees it. Hidden entirely in a
            personal campaign, where there is no one to hide a page from. */}
        {showVisibility && (
          <select
            value={visibility}
            onChange={(e) => setVisibility(e.target.value)}
            disabled={!canClassify}
            aria-label={t('wiki.visibilityLabel')}
            style={toolbarControl}
          >
            {visOptions(campaign, initial.visibility).map((v) => (
              <option key={v} value={v}>
                {t(visLabelKey(v, campaign))}
              </option>
            ))}
          </select>
        )}

        <select
          value={parentId}
          onChange={(e) => setParentId(e.target.value)}
          aria-label={t('wiki.parentLabel')}
          style={toolbarControl}
        >
          <option value="">{t('wiki.noParent')}</option>
          {parentOptions.map((p) => (
            <option key={p.id} value={p.id}>
              {p.title}
            </option>
          ))}
        </select>

        <span style={toolbarGroup}>
          <button
            type="button"
            onClick={() => wrapSelection('**', '**')}
            title={t('wiki.bold')}
            aria-label={t('wiki.bold')}
            style={iconBtn}
          >
            <LuBold size={14} />
          </button>
          <button
            type="button"
            onClick={() => wrapSelection('_', '_')}
            title={t('wiki.italic')}
            aria-label={t('wiki.italic')}
            style={iconBtn}
          >
            <LuItalic size={14} />
          </button>
          <button
            type="button"
            onClick={() => wrapSelection('~~', '~~')}
            title={t('wiki.strikethrough')}
            aria-label={t('wiki.strikethrough')}
            style={iconBtn}
          >
            <LuStrikethrough size={14} />
          </button>
          <button
            type="button"
            onClick={() => prefixLines('## ')}
            title={t('wiki.heading')}
            aria-label={t('wiki.heading')}
            style={iconBtn}
          >
            <LuHeading size={14} />
          </button>
          <button
            type="button"
            onClick={() => prefixLines('- ')}
            title={t('wiki.bulletList')}
            aria-label={t('wiki.bulletList')}
            style={iconBtn}
          >
            <LuList size={14} />
          </button>
          <button
            type="button"
            onClick={() => prefixLines('> ')}
            title={t('wiki.quote')}
            aria-label={t('wiki.quote')}
            style={iconBtn}
          >
            <LuQuote size={14} />
          </button>
        </span>

        {/* Drops the caret between the brackets, which opens the completion
            dropdown on the empty query — so the button now browses pages too. */}
        <button
          type="button"
          onClick={() => {
            const ta = bodyRef.current
            // Where the caret lands once "[[]]" is in: between the two pairs.
            // Computed up front rather than read back a frame later, so this
            // doesn't race insertAtCursor's own caret restore.
            const caret = (ta?.selectionStart ?? body.length) + 2
            insertAtCursor('[[]]')
            requestAnimationFrame(() => {
              if (!ta) return
              ta.setSelectionRange(caret, caret)
              refreshSuggest(ta)
            })
          }}
          style={toolbarBtn}
        >
          <LuLink2 size={13} /> {t('wiki.insertLink')}
        </button>
        <button type="button" onClick={() => setShowEmbedPicker(true)} style={toolbarBtn}>
          <LuBookOpen size={13} /> {t('wiki.insertEmbed')}
        </button>
        {/* GM-only, and deliberately not tied to authorship: a ||secret|| hides
            text from players inside an otherwise shared page, so it is the GM's
            tool wherever the page came from. A player editing a GM page never
            receives the spans; they are re-merged server-side on save. A secret is
            its writer's own, so where there are other GMs a second button marks
            one for all of them. */}
        {isOwner && (
          <button
            type="button"
            onClick={() => wrapSelection('||', '||')}
            title={t(severalGms ? 'wiki.insertOwnSecretHint' : 'wiki.insertSecretHint')}
            style={toolbarBtn}
          >
            <LuEyeOff size={13} /> {t(severalGms ? 'wiki.insertOwnSecret' : 'wiki.insertSecret')}
          </button>
        )}
        {isOwner && severalGms && (
          <button
            type="button"
            onClick={() => wrapSelection(`||${ALL_GMS_TAG} `, '||')}
            title={t('wiki.insertGmsSecretHint')}
            style={toolbarBtn}
          >
            <LuCrown size={13} /> {t('wiki.insertGmsSecret')}
          </button>
        )}
        <button
          type="button"
          onClick={() => setShowPreview((v) => !v)}
          aria-pressed={showPreview}
          style={showPreview ? { ...toolbarBtn, ...toolbarBtnActive } : toolbarBtn}
        >
          <LuEye size={13} /> {t('wiki.preview')}
        </button>
      </div>

      {/* Private share picker — the author's list of who else gets in. */}
      {showVisibility && canClassify && visibility === 'members' && (
        <div
          style={{
            border: '1px solid var(--border)',
            borderRadius: 8,
            padding: '10px 12px',
            background: 'var(--bg-deep)',
            flexShrink: 0,
          }}
        >
          <div style={{ fontSize: 12, color: 'var(--text-muted)', marginBottom: 8 }}>
            {t('wiki.shareWith')}
          </div>
          <ShareAccessTable
            members={members}
            readIds={sharedIds}
            writeIds={writeIds}
            onChange={(reads, writes) => {
              setSharedIds(reads)
              setWriteIds(writes)
            }}
            // Short, so a large table leaves the room to the text below.
            maxHeight="min(160px, 20vh)"
            background="var(--bg-deep)"
          />
        </div>
      )}

      {/* Editor + live preview. When filling the viewport the row takes the
          leftover height and each pane scrolls inside itself, so the buttons
          below stay put; otherwise it keeps the original content-sized flow. */}
      <div
        style={{
          display: 'flex',
          gap: 14,
          flexWrap: 'wrap',
          flex: fillHeight ? '1 1 auto' : undefined,
          minHeight: 0,
        }}
      >
        <div
          style={{
            flex: '1 1 360px',
            minWidth: 280,
            position: 'relative',
            display: 'flex',
            flexDirection: 'column',
            minHeight: 0,
          }}
        >
          <div style={{ ...paneLabel, flexShrink: 0 }}>{t('wiki.markdown')}</div>
          <textarea
            ref={bodyRef}
            value={body}
            onChange={(e) => {
              setBody(e.target.value)
              refreshSuggest(e.target)
            }}
            onKeyDown={onBodyKeyDown}
            // Cursor moves (clicks, arrows) can leave or enter a "[[", so
            // re-evaluate after the selection has settled.
            onSelect={(e) => refreshSuggest(e.target as HTMLTextAreaElement)}
            onBlur={closeSuggest}
            placeholder={t('wiki.bodyPlaceholder')}
            // Only the least it is when it fills the space left: a taller one would
            // push its own last lines out of view.
            rows={fillHeight ? 4 : 20}
            aria-label={t('wiki.markdown')}
            aria-autocomplete="list"
            // Focus stays here while the arrow keys move through [[ suggestions,
            // so the highlighted one is pointed at rather than focused.
            aria-controls={suggestOpen ? suggestListId : undefined}
            aria-activedescendant={
              suggestOpen ? linkOptionId(suggestListId, suggestIndex) : undefined
            }
            style={{
              width: '100%',
              padding: '12px 14px',
              background: 'var(--bg-card)',
              border: '1px solid var(--border-control)',
              borderRadius: 10,
              color: 'var(--text)',
              fontSize: 14,
              lineHeight: 1.6,
              // Filling the viewport, the textarea is sized by the flex row and
              // scrolls its own overflow, so manual resizing would fight it.
              ...(fillHeight
                ? { flex: '1 1 auto', minHeight: 0, resize: 'none' }
                : { resize: 'vertical' }),
              fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
              boxSizing: 'border-box',
            }}
          />
          {suggest && (
            <WikiLinkAutocomplete
              id={suggestListId}
              matches={suggestMatches}
              position={{ top: suggest.top, left: suggest.left }}
              activeIndex={suggestIndex}
              onActiveIndexChange={setSuggestIndex}
              onAccept={acceptSuggestion}
            />
          )}
        </div>
        {showPreview && (
          <div
            style={{
              flex: '1 1 360px',
              minWidth: 280,
              display: 'flex',
              flexDirection: 'column',
              minHeight: 0,
            }}
          >
            <div style={{ ...paneLabel, flexShrink: 0 }}>
              <LuEye size={12} style={{ verticalAlign: 'middle', marginRight: 4 }} />
              {t('wiki.preview')}
            </div>
            <div
              style={{
                padding: '12px 14px',
                background: 'var(--bg-card)',
                border: '1px solid var(--border)',
                borderRadius: 10,
                minHeight: 200,
                ...(fillHeight ? { flex: '1 1 auto', minHeight: 0, overflowY: 'auto' } : undefined),
              }}
            >
              <WikiMarkdown
                // The preview stands in for the note, whose body sits under the
                // campaign's h1 and the note title's h2.
                headingLevelOffset={2}
                body={body}
                campaignId={campaign.id}
                pages={allPages}
                currentPageId={page?.id ?? null}
              />
            </div>
          </div>
        )}
      </div>

      {saver.error && (
        <div role="alert" style={{ color: 'var(--danger)', fontSize: 13, flexShrink: 0 }}>
          {saver.error}
        </div>
      )}

      {/* Sticks to the bottom of the screen where the editor is longer than it
          (a phone, a short window), so Save is never scrolled out of reach. */}
      <div
        style={{
          display: 'flex',
          gap: 10,
          alignItems: 'center',
          justifyContent: 'flex-end',
          flexShrink: 0,
          position: 'sticky',
          bottom: 0,
          zIndex: 5,
          padding: '8px 0',
          background: 'var(--bg-deep)',
        }}
      >
        <SaveStatus
          state={saver.state}
          dirty={saver.dirty}
          savesItself={saver.savesItself}
          draftKept={saver.draftKept}
        />
        <button type="button" onClick={() => void cancel()} disabled={saving} style={ghostBtn}>
          {t('common.cancel')}
        </button>
        <button
          type="button"
          onClick={() => void save(true)}
          disabled={saving}
          title={t('wiki.saveHint')}
          style={goldBtn}
        >
          {saving ? t('wiki.saving') : t('common.save')}
        </button>
      </div>

      {showEmbedPicker && (
        <GrimoireEmbedPicker
          campaignId={campaign.id}
          groupOrder={campaign.resource_group_order}
          onInsert={(token) => {
            insertAtCursor(token)
            setShowEmbedPicker(false)
          }}
          onClose={() => setShowEmbedPicker(false)}
        />
      )}
    </div>
  )
}
