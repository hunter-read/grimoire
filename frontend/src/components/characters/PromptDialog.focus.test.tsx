import { describe, it, expect, vi } from 'vitest'
import { useRef, useState } from 'react'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import PromptDialog from './PromptDialog'
import ChoiceDialog from './ChoiceDialog'
import useDialogFocus from '../../hooks/useDialogFocus'
import type { SheetPrompt } from './sheetPrompts'

const PROMPT: SheetPrompt = {
  label: 'Level up',
  steps: [
    { key: 'hp', type: 'number', label: 'Hit points', average: '6', min: 0 },
    {
      key: 'kind',
      type: 'select',
      label: 'Improvement',
      options: [
        { value: 'asi', label: 'Ability Score Improvement' },
        { value: 'feat', label: 'Feat' },
      ],
    },
    {
      key: 'skills',
      type: 'choose',
      label: 'Skills',
      target: 'skills',
      count: 1,
      options: ['Arcana', 'History'],
    },
  ],
  apply: [],
}

const DOCUMENT = { fields: { skills: { type: 'multiselect', options: ['Arcana', 'History'] } } }

/** A sheet editor dialog holding the button that opens the prompt over it. */
function Sheet({ onCloseSheet, onSkip }: { onCloseSheet: () => void; onSkip: () => void }) {
  const ref = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  useDialogFocus(ref, { onClose: onCloseSheet })
  return (
    <div ref={ref} role="dialog" aria-label="Sheet">
      <button type="button" onClick={() => setOpen(true)}>
        Level up
      </button>
      {open ? (
        <PromptDialog
          prompt={PROMPT}
          document={DOCUMENT}
          data={{}}
          context={{}}
          onSkip={() => {
            onSkip()
            setOpen(false)
          }}
        />
      ) : null}
    </div>
  )
}

describe('PromptDialog keyboard focus', () => {
  it('moves focus in, keeps Tab inside, closes alone on Escape, and returns focus', async () => {
    const onCloseSheet = vi.fn()
    const onSkip = vi.fn()
    render(<Sheet onCloseSheet={onCloseSheet} onSkip={onSkip} />)
    const opener = screen.getByRole('button', { name: 'Level up' })
    await userEvent.click(opener)

    const prompt = await screen.findByRole('dialog', { name: 'Level up' })
    await waitFor(() => expect(prompt.contains(document.activeElement)).toBe(true))

    // Round the whole dialog and then some: focus never leaves it.
    for (let i = 0; i < 12; i += 1) {
      await userEvent.tab()
      expect(prompt.contains(document.activeElement)).toBe(true)
    }
    await userEvent.tab({ shift: true })
    expect(prompt.contains(document.activeElement)).toBe(true)

    await userEvent.keyboard('{Escape}')
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Level up' })).toBeNull())
    expect(onSkip).toHaveBeenCalledTimes(1)
    expect(onCloseSheet).not.toHaveBeenCalled()
    expect(document.activeElement).toBe(opener)
  })

  it('still hears Escape after a click on its text', async () => {
    const onSkip = vi.fn()
    render(
      <PromptDialog prompt={PROMPT} document={DOCUMENT} data={{}} context={{}} onSkip={onSkip} />
    )
    // A click on plain text focuses the dialog, not the page behind it.
    await userEvent.click(screen.getByRole('heading', { name: 'Level up' }))
    expect(screen.getByRole('dialog', { name: 'Level up' })).toHaveFocus()
    await userEvent.keyboard('{Escape}')
    expect(onSkip).toHaveBeenCalledTimes(1)
  })

  it('groups each step’s options under the step’s name', () => {
    render(<PromptDialog prompt={PROMPT} document={DOCUMENT} data={{}} context={{}} />)
    const improvement = screen.getByRole('radiogroup', { name: 'Improvement' })
    expect(improvement).toContainElement(screen.getByLabelText('Feat'))
    const skills = screen.getByRole('group', { name: 'Skills' })
    expect(skills).toContainElement(screen.getByLabelText('Arcana'))
  })
})

describe('ChoiceDialog keyboard focus', () => {
  it('starts in the dialog and names its checkboxes after the choice', async () => {
    const onSkip = vi.fn()
    render(
      <ChoiceDialog
        choice={{ count: 1, options: ['Arcana', 'History'], label: 'Pick a skill' }}
        onSkip={onSkip}
      />
    )
    const dialog = screen.getByRole('dialog', { name: 'Pick a skill' })
    expect(dialog.contains(document.activeElement)).toBe(true)
    expect(screen.getByRole('group', { name: 'Pick a skill' })).toContainElement(
      screen.getByLabelText('Arcana')
    )
    await userEvent.keyboard('{Escape}')
    expect(onSkip).toHaveBeenCalledTimes(1)
  })
})
