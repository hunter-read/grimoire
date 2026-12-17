import { describe, it, expect, vi } from 'vitest'
import { useState } from 'react'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import CategoryPicker from './CategoryPicker'

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k: string, o?: { name?: string }) => (o ? `${k}:${o.name}` : k) }),
}))

const options = [
  { value: 'core', label: 'Core Rulebooks' },
  { value: 'adventure', label: 'Adventures & Modules' },
  { value: 'my-custom', label: 'my-custom' },
]

function Harness({ initial = 'core' }) {
  const [value, setValue] = useState(initial)
  return (
    <div>
      <CategoryPicker value={value} onChange={setValue} options={options} />
      <output data-testid="val">{value}</output>
    </div>
  )
}

describe('CategoryPicker', () => {
  it('shows the friendly label for the current slug when not editing', () => {
    render(<Harness />)
    expect(screen.getByRole<HTMLInputElement>('combobox').value).toBe('Core Rulebooks')
  })

  it('takes an accessible name of its own', () => {
    render(
      <CategoryPicker value="core" onChange={() => {}} options={options} ariaLabel="On Midgard" />
    )
    expect(screen.getByRole('combobox', { name: 'On Midgard' })).toBeTruthy()
  })

  it('keeps the current value when Enter is pressed before typing', () => {
    render(<Harness initial="adventure" />)
    const input = screen.getByRole('combobox')
    fireEvent.focus(input)
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(screen.getByTestId('val').textContent).toBe('adventure')
  })

  it('closes when focus leaves it, and stays open for focus inside', () => {
    render(
      <div>
        <Harness />
        <button type="button">after</button>
      </div>
    )
    const input = screen.getByRole('combobox')
    fireEvent.focus(input)
    const option = screen.getAllByRole('option')[1]
    fireEvent.blur(input, { relatedTarget: option })
    expect(screen.getAllByRole('option').length).toBeGreaterThan(0)
    fireEvent.blur(input, { relatedTarget: screen.getByRole('button', { name: 'after' }) })
    expect(screen.queryByRole('option')).toBeNull()
    expect((input as HTMLInputElement).value).toBe('Core Rulebooks')
  })

  it('reopens on a click after a pick, with focus still in the input', async () => {
    render(<Harness />)
    const input = screen.getByRole('combobox')
    await userEvent.click(input)
    await userEvent.click(screen.getByRole('option', { name: 'Adventures & Modules' }))
    expect(screen.getByTestId('val').textContent).toBe('adventure')
    expect(document.activeElement).toBe(input)
    expect(screen.queryByRole('option')).toBeNull()
    await userEvent.click(input)
    expect(screen.getAllByRole('option').length).toBe(3)
  })

  it('keeps a pick when Enter is pressed again with the list closed', async () => {
    render(<Harness />)
    const input = screen.getByRole('combobox')
    await userEvent.click(input)
    await userEvent.type(input, 'adv')
    await userEvent.click(screen.getByRole('option', { name: 'Adventures & Modules' }))
    await userEvent.keyboard('{Enter}')
    expect(screen.getByTestId('val').textContent).toBe('adventure')
    // That Enter opened the list, on the current value.
    const selected = screen.getAllByRole('option').find((o) => o.ariaSelected === 'true')
    expect(selected?.textContent).toBe('Adventures & Modules')
    await userEvent.keyboard('{Escape}{Enter}{Enter}')
    expect(screen.getByTestId('val').textContent).toBe('adventure')
  })

  it('scrolls the highlighted row into view', () => {
    const scrolled = vi.fn()
    const original = Element.prototype.scrollIntoView
    Element.prototype.scrollIntoView = scrolled
    try {
      render(<Harness initial="my-custom" />)
      fireEvent.focus(screen.getByRole('combobox'))
      expect(scrolled).toHaveBeenCalledWith({ block: 'nearest' })
      expect(scrolled.mock.contexts.at(-1)).toBe(screen.getByRole('option', { name: 'my-custom' }))
    } finally {
      Element.prototype.scrollIntoView = original
    }
  })

  it('lets Tab leave for the next control, closing the list', async () => {
    render(
      <div>
        <Harness />
        <button type="button">after</button>
      </div>
    )
    await userEvent.click(screen.getByRole('combobox'))
    expect(screen.getAllByRole('option').length).toBe(3)
    await userEvent.tab()
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'after' }))
    expect(screen.queryByRole('option')).toBeNull()
  })

  it('replaces the label when typing after a pick', async () => {
    render(<Harness />)
    const input = screen.getByRole('combobox')
    await userEvent.click(input)
    await userEvent.click(screen.getByRole('option', { name: 'Adventures & Modules' }))
    await userEvent.keyboard('my')
    expect((input as HTMLInputElement).value).toBe('my')
    expect(screen.getAllByRole('option')[0].textContent).toBe('my-custom')
  })

  it('replaces the label when the parent applies the pick later', async () => {
    function Deferred() {
      const [value, setValue] = useState('core')
      return (
        <CategoryPicker
          value={value}
          onChange={(v) => setTimeout(() => setValue(v), 20)}
          options={options}
        />
      )
    }
    render(<Deferred />)
    const input = screen.getByRole<HTMLInputElement>('combobox')
    await userEvent.click(input)
    await userEvent.click(screen.getByRole('option', { name: 'Adventures & Modules' }))
    await waitFor(() => expect(input.value).toBe('Adventures & Modules'))
    await userEvent.keyboard('my')
    expect(input.value).toBe('my')
  })

  it('opens a closed list on the current value with ArrowDown', async () => {
    render(<Harness />)
    const input = screen.getByRole('combobox')
    await userEvent.click(input)
    await userEvent.keyboard('{Escape}{ArrowDown}')
    const selected = screen.getAllByRole('option').find((o) => o.ariaSelected === 'true')
    expect(selected?.textContent).toBe('Core Rulebooks')
    await userEvent.keyboard('{ArrowDown}')
    const next = screen.getAllByRole('option').find((o) => o.ariaSelected === 'true')
    expect(next?.textContent).toBe('Adventures & Modules')
  })

  it('moves the highlight with the pointer only when it actually moves', () => {
    render(<Harness />)
    fireEvent.focus(screen.getByRole('combobox'))
    const [, adventure, custom] = screen.getAllByRole('option')
    fireEvent.mouseMove(adventure, { clientX: 5, clientY: 40 })
    expect(adventure.ariaSelected).toBe('true')
    // A row scrolled under a pointer at rest reports the same position.
    fireEvent.mouseMove(custom, { clientX: 5, clientY: 40 })
    expect(adventure.ariaSelected).toBe('true')
    fireEvent.mouseMove(custom, { clientX: 5, clientY: 70 })
    expect(custom.ariaSelected).toBe('true')
  })

  it('offers an empty-value reset option only before typing', () => {
    const withReset = [{ value: '', label: 'Its own category (Core Rulebooks)' }, ...options]
    render(<CategoryPicker value="adventure" onChange={() => {}} options={withReset} />)
    const input = screen.getByRole('combobox')
    fireEvent.focus(input)
    expect(screen.getAllByRole('option')[0].textContent).toBe('Its own category (Core Rulebooks)')
    fireEvent.change(input, { target: { value: 'core' } })
    expect(screen.getAllByRole('option').map((o) => o.textContent)).toEqual(['Core Rulebooks'])
  })

  it('lists options on focus and filters as you type', async () => {
    render(<Harness />)
    const input = screen.getByRole('combobox')
    fireEvent.focus(input)
    expect(screen.getAllByRole('option').length).toBeGreaterThanOrEqual(3)
    fireEvent.change(input, { target: { value: 'advent' } })
    const labels = screen.getAllByRole('option').map((o) => o.textContent)
    expect(labels).toContain('Adventures & Modules')
    expect(labels).not.toContain('Core Rulebooks')
  })

  it('commits the picked slug (not the label)', async () => {
    render(<Harness />)
    fireEvent.focus(screen.getByRole('combobox'))
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'advent' } })
    await userEvent.click(screen.getByRole('option', { name: 'Adventures & Modules' }))
    expect(screen.getByTestId('val').textContent).toBe('adventure')
  })

  it('offers a create row for a brand-new value, slugified', async () => {
    render(<Harness />)
    fireEvent.focus(screen.getByRole('combobox'))
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'My New Cat!' } })
    await userEvent.click(screen.getByRole('option', { name: /createCategory/ }))
    expect(screen.getByTestId('val').textContent).toBe('my-new-cat')
  })

  it('does not offer create for an existing slug', () => {
    render(<Harness />)
    fireEvent.focus(screen.getByRole('combobox'))
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'core' } })
    expect(screen.queryByRole('option', { name: /createCategory/ })).not.toBeInTheDocument()
  })

  it('commits the active option on Enter after arrow navigation', async () => {
    render(<Harness />)
    const input = screen.getByRole('combobox')
    fireEvent.focus(input)
    fireEvent.keyDown(input, { key: 'ArrowDown' })
    fireEvent.keyDown(input, { key: 'ArrowUp' })
    fireEvent.keyDown(input, { key: 'Enter' })
    // Enter commits some option (a valid slug).
    expect(['core', 'adventure', 'my-custom']).toContain(screen.getByTestId('val').textContent)
  })

  it('closes the list on Escape without changing the value', () => {
    render(<Harness />)
    const input = screen.getByRole('combobox')
    fireEvent.focus(input)
    fireEvent.change(input, { target: { value: 'advent' } })
    fireEvent.keyDown(input, { key: 'Escape' })
    expect(screen.queryByRole('option')).not.toBeInTheDocument()
    expect(screen.getByTestId('val').textContent).toBe('core')
  })

  it('closes the dropdown when clicking outside', () => {
    render(
      <div>
        <Harness />
        <button>outside</button>
      </div>
    )
    fireEvent.focus(screen.getByRole('combobox'))
    expect(screen.getAllByRole('option').length).toBeGreaterThan(0)
    fireEvent.mouseDown(screen.getByText('outside'))
    expect(screen.queryByRole('option')).not.toBeInTheDocument()
  })
})
