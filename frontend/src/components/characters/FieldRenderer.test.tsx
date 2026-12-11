import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import FieldRenderer from './FieldRenderer'

describe('FieldRenderer', () => {
  describe('a Markdown text area', () => {
    const definition = { type: 'textarea', label: 'Attacks', format: 'markdown' }
    const value = '1. **Ghost Strike!** Lunges.\n2. **Touch of Death!** Grabs.'

    it('is drawn as Markdown when read', () => {
      render(<FieldRenderer name="attacks" definition={definition} value={value} readOnly />)
      expect(screen.getAllByRole('listitem')).toHaveLength(2)
      expect(screen.getByText('Ghost Strike!').tagName).toBe('STRONG')
    })

    it('links to a page of a book', () => {
      render(
        <FieldRenderer
          name="attacks"
          definition={definition}
          value="[Rules, p. 87](/library/book/7?page=89)"
          readOnly
        />
      )
      expect(screen.getByRole('link', { name: 'Rules, p. 87' })).toHaveAttribute(
        'href',
        '/library/book/7?page=89'
      )
    })

    it('is drawn in a list column too', () => {
      render(
        <FieldRenderer
          name="rows"
          definition={{ type: 'list', columns: [{ key: 'text', ...definition }] }}
          value={[{ text: '**Claw**' }]}
          readOnly
        />
      )
      expect(screen.getByText('Claw').tagName).toBe('STRONG')
    })

    it('is drawn in a per-entry field too', () => {
      render(
        <FieldRenderer
          name="spells"
          definition={{
            type: 'content_list',
            content_type: 'spell',
            per_entry_fields: { notes: definition },
          }}
          value={[{ _ref: 'fireball', _per: { notes: '**Claw**' } }]}
          entries={{ fireball: { name: 'Fireball', data: {} } }}
          readOnly
        />
      )
      expect(screen.getByText('Claw').tagName).toBe('STRONG')
    })

    it('is edited as it was written', () => {
      render(<FieldRenderer name="attacks" definition={definition} value={value} />)
      expect(screen.getByLabelText('Attacks')).toHaveValue(value)
    })

    it('never draws raw HTML', () => {
      const { container } = render(
        <FieldRenderer name="attacks" definition={definition} value={'<b id="x">Hi</b>'} readOnly />
      )
      expect(container.querySelector('#x')).toBeNull()
    })

    it('shows a dash when empty, and plain text without the flag', () => {
      const { rerender } = render(
        <FieldRenderer name="attacks" definition={definition} value="" readOnly />
      )
      expect(screen.getByText('—')).toBeInTheDocument()
      rerender(
        <FieldRenderer name="attacks" definition={{ type: 'textarea' }} value="**Hi**" readOnly />
      )
      expect(screen.getByText('**Hi**')).toBeInTheDocument()
    })
  })

  describe('editable mode', () => {
    it('renders a text field and reports changes', async () => {
      const onChange = vi.fn()
      render(
        <FieldRenderer
          name="hero"
          definition={{ type: 'text', label: 'Hero' }}
          value=""
          onChange={onChange}
        />
      )
      await userEvent.type(screen.getByLabelText('Hero'), 'A')
      expect(onChange).toHaveBeenCalledWith('A')
    })

    it('renders a number field that reports numbers, not strings', async () => {
      const onChange = vi.fn()
      render(
        <FieldRenderer
          name="str"
          definition={{ type: 'number', label: 'Strength' }}
          value={null}
          onChange={onChange}
        />
      )
      await userEvent.type(screen.getByLabelText('Strength'), '7')
      expect(onChange).toHaveBeenCalledWith(7)
    })

    it('reports an emptied number as null rather than 0', async () => {
      const onChange = vi.fn()
      render(
        <FieldRenderer
          name="str"
          definition={{ type: 'number', label: 'Strength' }}
          value={5}
          onChange={onChange}
        />
      )
      await userEvent.clear(screen.getByLabelText('Strength'))
      expect(onChange).toHaveBeenCalledWith(null)
    })

    it('renders a checkbox', async () => {
      const onChange = vi.fn()
      render(
        <FieldRenderer
          name="inspired"
          definition={{ type: 'checkbox', label: 'Inspired' }}
          value={false}
          onChange={onChange}
        />
      )
      await userEvent.click(screen.getByLabelText('Inspired'))
      expect(onChange).toHaveBeenCalledWith(true)
    })

    it('renders a textarea', async () => {
      const onChange = vi.fn()
      render(
        <FieldRenderer
          name="notes"
          definition={{ type: 'textarea', label: 'Notes' }}
          value=""
          onChange={onChange}
        />
      )
      await userEvent.type(screen.getByLabelText('Notes'), 'x')
      expect(onChange).toHaveBeenCalledWith('x')
    })

    it('renders a select with its options', async () => {
      const onChange = vi.fn()
      render(
        <FieldRenderer
          name="class_name"
          definition={{
            type: 'select',
            label: 'Class',
            options: [
              { value: 'fighter', label: 'Fighter' },
              { value: 'wizard', label: 'Wizard' },
            ],
          }}
          value=""
          onChange={onChange}
        />
      )
      await userEvent.selectOptions(screen.getByLabelText('Class'), 'wizard')
      expect(onChange).toHaveBeenCalledWith('wizard')
    })

    it('accepts plain-string select options', () => {
      render(
        <FieldRenderer
          name="size"
          definition={{ type: 'select', label: 'Size', options: ['small', 'large'] }}
          value="large"
        />
      )
      expect(screen.getByLabelText('Size')).toHaveValue('large')
    })

    it('falls back to the field name when no label is given', () => {
      render(<FieldRenderer name="hit_points" definition={{ type: 'text' }} value="" />)
      expect(screen.getByLabelText('hit_points')).toBeInTheDocument()
    })
  })

  describe('read-only mode', () => {
    it('renders text rather than an input', () => {
      render(
        <FieldRenderer
          name="str"
          definition={{ type: 'number', label: 'Strength' }}
          value={16}
          readOnly
        />
      )
      expect(screen.getByText('16')).toBeInTheDocument()
      expect(screen.queryByRole('spinbutton')).not.toBeInTheDocument()
    })

    it('shows a tick for a checked checkbox and a dash for an empty value', () => {
      const { unmount } = render(
        <FieldRenderer name="a" definition={{ type: 'checkbox' }} value readOnly />
      )
      expect(screen.getByText('✓')).toBeInTheDocument()
      unmount()

      render(<FieldRenderer name="b" definition={{ type: 'text' }} value="" readOnly />)
      expect(screen.getByText('—')).toBeInTheDocument()
    })

    it("shows a select option's label rather than its stored value", () => {
      render(
        <FieldRenderer
          name="class_name"
          definition={{
            type: 'select',
            options: [{ value: 'fighter', label: 'Fighter' }],
          }}
          value="fighter"
          readOnly
        />
      )
      expect(screen.getByText('Fighter')).toBeInTheDocument()
      expect(screen.queryByText('fighter')).not.toBeInTheDocument()
    })
  })
})

describe('FieldRenderer — derived values', () => {
  it('marks a value worked out from the player’s choices', () => {
    render(
      <FieldRenderer
        name="speed"
        definition={{ type: 'number' }}
        value={25}
        derived
        onChange={vi.fn()}
      />
    )
    // A quiet icon rather than a word, named for assistive technology.
    expect(screen.getByRole('img', { name: /Set from your choices/ })).toBeInTheDocument()
    // Still an ordinary editable field.
    expect(screen.getByRole('spinbutton')).not.toBeDisabled()
  })

  it('offers a way back once the player has typed over it', async () => {
    const onReset = vi.fn()
    render(
      <FieldRenderer
        name="speed"
        definition={{ type: 'number' }}
        value={40}
        onReset={onReset}
        onChange={vi.fn()}
      />
    )
    await userEvent.click(screen.getByLabelText('Use the automatic value'))
    expect(onReset).toHaveBeenCalled()
  })

  it('draws a plain field exactly as before', () => {
    render(<FieldRenderer name="hp" definition={{ type: 'number' }} value={7} onChange={vi.fn()} />)
    expect(screen.queryByRole('img', { name: /Set from your choices/ })).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Use the automatic value')).not.toBeInTheDocument()
  })

  describe('image fields', () => {
    it('draws an image field, unavailable outside a character', () => {
      render(
        <FieldRenderer
          name="arms"
          definition={{ type: 'image', label: 'Arms' }}
          value="arms-0123456789abcdef.png"
          onChange={vi.fn()}
        />
      )
      expect(screen.getByRole('group', { name: 'Arms' })).toBeInTheDocument()
      expect(screen.getByText('No image')).toBeInTheDocument()
    })
  })

  it('shows a value that is not text or a number as empty in a control', () => {
    render(
      <FieldRenderer
        name="hero"
        definition={{ type: 'text', label: 'Hero' }}
        value={{ odd: true }}
        onChange={vi.fn()}
      />
    )
    expect(screen.getByLabelText('Hero')).toHaveValue('')
  })

  describe('a number with a stepper', () => {
    const hp = { type: 'number', label: 'HP', min: 0, max: 20 }

    it('draws −/+ around the box, which still takes a typed number', async () => {
      const onChange = vi.fn()
      render(<FieldRenderer name="hp" definition={hp} value={5} onChange={onChange} stepper="" />)
      expect(screen.getByRole('spinbutton')).toHaveValue(5)
      await userEvent.click(screen.getByRole('button', { name: 'Increase HP' }))
      expect(onChange).toHaveBeenCalledWith(6)
      expect(screen.queryByRole('button', { name: 'Reset HP' })).not.toBeInTheDocument()
    })

    it('keeps a compact box between the buttons', () => {
      render(
        <FieldRenderer
          name="hp"
          definition={hp}
          value={5}
          onChange={vi.fn()}
          variant="compact"
          stepper=""
        />
      )
      expect(screen.queryByRole('spinbutton')).not.toBeInTheDocument()
      expect(screen.getByDisplayValue('5')).toHaveAttribute('inputmode', 'numeric')
      expect(screen.getByRole('button', { name: 'Decrease HP' })).toBeInTheDocument()
    })

    it('resets to the field’s default', async () => {
      const onChange = vi.fn()
      render(
        <FieldRenderer
          name="hp"
          definition={{ ...hp, default: 10 }}
          value={4}
          onChange={onChange}
          stepper="reset"
        />
      )
      await userEvent.click(screen.getByRole('button', { name: 'Reset HP' }))
      expect(onChange).toHaveBeenCalledWith(10)
    })

    it('holds a default past the bounds to them, and reads a default written as text', async () => {
      const onChange = vi.fn()
      const { rerender } = render(
        <FieldRenderer
          name="hp"
          definition={{ ...hp, default: 25 }}
          value={4}
          onChange={onChange}
          stepper="reset"
        />
      )
      await userEvent.click(screen.getByRole('button', { name: 'Reset HP' }))
      expect(onChange).toHaveBeenLastCalledWith(20)
      rerender(
        <FieldRenderer
          name="hp"
          definition={{ ...hp, default: '10' }}
          value={4}
          onChange={onChange}
          stepper="reset"
        />
      )
      await userEvent.click(screen.getByRole('button', { name: 'Reset HP' }))
      expect(onChange).toHaveBeenLastCalledWith(10)
    })

    it('resets a field with no default to zero, within its bounds', async () => {
      const onChange = vi.fn()
      render(
        <FieldRenderer
          name="hp"
          definition={{ type: 'number', label: 'HP', min: 1 }}
          value={4}
          onChange={onChange}
          stepper="reset"
        />
      )
      await userEvent.click(screen.getByRole('button', { name: 'Reset HP' }))
      expect(onChange).toHaveBeenCalledWith(1)
    })

    it('adds no second reset to a field worked out by default_from', () => {
      render(
        <FieldRenderer
          name="hp"
          definition={{ ...hp, default_from: 'level * 2' }}
          value={4}
          onChange={vi.fn()}
          onReset={vi.fn()}
          stepper="reset"
        />
      )
      expect(screen.queryByRole('button', { name: 'Reset HP' })).not.toBeInTheDocument()
      expect(screen.getByRole('button', { name: 'Use the automatic value' })).toBeInTheDocument()
    })

    it('is a plain value when read only', () => {
      render(<FieldRenderer name="hp" definition={hp} value={5} readOnly stepper="reset" />)
      expect(screen.queryByRole('button')).not.toBeInTheDocument()
      expect(screen.getByText('5')).toBeInTheDocument()
    })
  })
})
