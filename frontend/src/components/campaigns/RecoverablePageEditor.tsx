import { useState } from 'react'
import { useAuth } from '../../context/AuthContext'
import { clearDraft, draftKey, findDraft, readDraft } from '../../utils/noteDrafts'
import DraftPrompt from './DraftPrompt'
import PageEditor, { type PageEditorProps } from './PageEditor'
import { contentChanged, pageFields, settingsChanged } from './pageFields'
import type { FoundDraft, NoteDraft } from './usePageSaver'

/**
 * The page editor, offering back an unsaved edit of the same page first.
 *
 * Asked rather than restored outright: the page may have been saved from
 * another device since, and a private page would autosave the old text over it.
 */
export default function RecoverablePageEditor(props: PageEditorProps) {
  const { campaign, page, defaultParentId } = props
  const userId = useAuth()?.user?.id

  // The next draft worth offering. One that can't be read, or says what the
  // page already does, is dropped on the way.
  const next = (): FoundDraft | null => {
    const now = pageFields(page, defaultParentId)
    for (;;) {
      const key = findDraft(draftKey(userId, campaign.id, page?.id ?? null))
      if (!key) return null
      const draft = readDraft<NoteDraft>(key)
      if (draft && (contentChanged(draft.fields, now) || settingsChanged(draft.fields, now)))
        return { ...draft, key }
      clearDraft(key)
      // A browser that won't let go of it would be asked forever.
      if (readDraft(key)) return null
    }
  }
  const [found, setFound] = useState(next)
  const [restored, setRestored] = useState<FoundDraft | null>(null)

  if (!found) return <PageEditor {...props} restored={restored} />
  return (
    <DraftPrompt
      key={found.key}
      draft={found}
      outdated={!!page?.id && found.updatedAt !== (page.updated_at ?? null)}
      onRestore={() => {
        setRestored(found)
        setFound(null)
      }}
      onDiscard={() => {
        clearDraft(found.key)
        setFound(next())
      }}
    />
  )
}
