import { useTranslation } from 'react-i18next'
import type { SaveState } from './usePageSaver'

interface SaveStatusProps {
  state: SaveState
  dirty: boolean
  /** What is unsaved will be saved without pressing Save. */
  savesItself: boolean
  /** The browser holds a copy of it. */
  draftKept: boolean
}

/** Where the open page stands: saving, saved, or not saved yet. */
export default function SaveStatus({ state, dirty, savesItself, draftKept }: SaveStatusProps) {
  const { t } = useTranslation()
  let text = ''
  let problem = ''
  if (state === 'saving') text = t('wiki.saving')
  else if (state === 'conflict') problem = t('wiki.saveStatus.conflict')
  else if (state === 'shared') problem = t('wiki.saveStatus.shared')
  else if (state === 'failed') problem = t('wiki.saveStatus.failed')
  else if (dirty && !savesItself && draftKept) text = t('wiki.saveStatus.draft')
  else if (dirty) text = t('wiki.saveStatus.unsaved')
  else if (state === 'saved') text = t('wiki.saveStatus.saved')
  return (
    <span
      style={{
        flex: '1 1 auto',
        minWidth: 0,
        fontSize: 12,
        color: problem ? 'var(--danger)' : 'var(--text-muted)',
      }}
    >
      {text}
      {/* Only a problem is announced: "Saving…" every few seconds would talk over
          what is being written. Always here, or its first message goes unread. */}
      <span role="alert">{problem}</span>
    </span>
  )
}
