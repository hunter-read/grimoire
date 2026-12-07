import { useTranslation } from 'react-i18next'
import { LuX } from 'react-icons/lu'
import { findPrompt, pendingPrompts } from './sheetPrompts'
import type { PromptRequest } from './sheetPrompts'
import { iconBtn, ghostBtn, card } from './characterStyles'
import type { SheetDocument } from './LayoutRenderer'
import type { Values } from './useCharacterData'

interface Props {
  document: SheetDocument | null
  data: Values
  readOnly: boolean
  onReopen: (request: PromptRequest) => Promise<void>
  onDismiss: (request: PromptRequest) => void
}

/**
 * «Choices to make»: the prompts a pick opened and the player put off, each
 * one to open again or let go. Shown only to someone who can edit the sheet.
 */
export default function PendingPromptsNotice({
  document,
  data,
  readOnly,
  onReopen,
  onDismiss,
}: Props) {
  const { t } = useTranslation()

  return document && !readOnly && pendingPrompts(data).length ? (
    <div
      role="status"
      style={{
        ...card,
        display: 'flex',
        flexWrap: 'wrap',
        gap: 8,
        alignItems: 'center',
        padding: 12,
        marginBottom: 20,
        borderColor: 'var(--warning)',
        fontSize: 13,
      }}
    >
      <span style={{ color: 'var(--text-dim)' }}>{t('characters.promptPending')}</span>
      {pendingPrompts(data).map((request) => {
        const label = findPrompt(document, request.prompt)?.label || request.prompt
        return (
          <span
            key={`${request.prompt}:${request.source || ''}:${request.ref || ''}`}
            style={{ display: 'inline-flex', gap: 4, alignItems: 'center' }}
          >
            <button type="button" style={ghostBtn} onClick={() => void onReopen(request)}>
              {label}
            </button>
            <button
              type="button"
              style={iconBtn}
              aria-label={t('characters.promptDismiss', { name: label })}
              title={t('characters.promptDismiss', { name: label })}
              onClick={() => onDismiss(request)}
            >
              <LuX size={14} />
            </button>
          </span>
        )
      })}
    </div>
  ) : null
}
