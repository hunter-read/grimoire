import { useTranslation } from 'react-i18next'
import { LuCircleCheck } from 'react-icons/lu'

interface OIDCSavedTickProps {
  name: string
  savedField: string | null
  size: number
}

/** A field's "Saved" tick, in a live region so it is announced, not only seen. */
export default function OIDCSavedTick({ name, savedField, size }: OIDCSavedTickProps) {
  const { t } = useTranslation()
  return (
    <span role="status" style={{ display: 'inline-flex' }}>
      {savedField === name && (
        <>
          <LuCircleCheck size={size} aria-hidden="true" style={{ color: 'var(--green)' }} />
          <span className="visually-hidden">{t('common.saved')}</span>
        </>
      )}
    </span>
  )
}
