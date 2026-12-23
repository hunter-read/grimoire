import { useEffect, useRef, useState } from 'react'
import type { CSSProperties } from 'react'

interface InlineTextProps {
  value: string
  label: string
  placeholder?: string
  maxLength?: number
  multiline?: boolean
  onCommit: (value: string) => void
  style?: CSSProperties
}

const base: CSSProperties = {
  width: '100%',
  minWidth: 0,
  background: 'transparent',
  border: '1px solid transparent',
  borderRadius: 6,
  padding: '3px 6px',
  color: 'inherit',
  font: 'inherit',
}

/**
 * Text edited where it sits - a countdown's name, a pool's note. What is typed
 * is kept locally and saved when the box is left or Enter is pressed, so a
 * name is one save rather than one per letter. A change from elsewhere shows
 * unless something is being typed here, which wins.
 */
export default function InlineText({
  value,
  label,
  placeholder,
  maxLength = 120,
  multiline,
  onCommit,
  style,
}: InlineTextProps) {
  const [draft, setDraft] = useState(value)
  const typing = useRef(false)
  useEffect(() => {
    if (!typing.current) setDraft(value)
  }, [value])

  const type = (text: string) => {
    typing.current = true
    setDraft(text)
  }
  const commit = () => {
    if (!typing.current) return
    typing.current = false
    if (draft !== value) onCommit(draft)
  }
  const shared = {
    'aria-label': label,
    value: draft,
    placeholder,
    maxLength,
    onBlur: commit,
    className: 'gm-inline-text',
    style: { ...base, ...style },
  }
  if (multiline) {
    return (
      <textarea
        {...shared}
        rows={2}
        onChange={(event) => type(event.target.value)}
        style={{ ...shared.style, resize: 'vertical' }}
      />
    )
  }
  return (
    <input
      {...shared}
      onChange={(event) => type(event.target.value)}
      onKeyDown={(event) => {
        if (event.key === 'Enter') {
          event.preventDefault()
          commit()
        } else if (event.key === 'Escape') {
          typing.current = false
          setDraft(value)
        }
      }}
    />
  )
}
