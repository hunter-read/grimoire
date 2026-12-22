import { describe, it, expect, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import SearchInput from './SearchInput'

describe('SearchInput', () => {
  it('renders with a placeholder and forwards typed input', async () => {
    const onChange = vi.fn()
    render(<SearchInput value="" onChange={onChange} placeholder="Filter maps…" />)
    const input = screen.getByPlaceholderText('Filter maps…')
    await userEvent.type(input, 'd')
    expect(onChange).toHaveBeenCalledWith('d')
  })

  it('uses the placeholder as the aria-label by default', () => {
    render(<SearchInput value="" onChange={vi.fn()} placeholder="Filter tokens…" />)
    expect(screen.getByLabelText('Filter tokens…')).toBeInTheDocument()
  })

  it('prefers an explicit ariaLabel over the placeholder', () => {
    render(
      <SearchInput value="" onChange={vi.fn()} placeholder="Search" ariaLabel="Search audio" />
    )
    expect(screen.getByLabelText('Search audio')).toBeInTheDocument()
  })

  it('reports Enter, but not the one that accepts an input method word', () => {
    const onEnter = vi.fn()
    render(<SearchInput value="龍" onChange={vi.fn()} onEnter={onEnter} placeholder="Search" />)
    const input = screen.getByPlaceholderText('Search')
    fireEvent.keyDown(input, { key: 'Enter', isComposing: true })
    fireEvent.keyDown(input, { key: 'a' })
    expect(onEnter).not.toHaveBeenCalled()
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(onEnter).toHaveBeenCalledOnce()
  })

  it('hides the clear button when empty', () => {
    render(<SearchInput value="" onChange={vi.fn()} placeholder="Search" />)
    expect(screen.queryByRole('button', { name: /clear search/i })).not.toBeInTheDocument()
  })

  it('shows a clear button when there is a value and clears on click', async () => {
    const onChange = vi.fn()
    render(<SearchInput value="dragon" onChange={onChange} placeholder="Search" />)
    await userEvent.click(screen.getByRole('button', { name: /clear search/i }))
    expect(onChange).toHaveBeenCalledWith('')
  })

  it('shows its shortcut while empty and unfocused, and names it', () => {
    const { rerender } = render(
      <SearchInput value="" onChange={() => {}} placeholder="Find" shortcut="/" />
    )
    const input = screen.getByRole('textbox', { name: 'Find' })
    expect(input).toHaveAttribute('aria-keyshortcuts', '/')
    expect(document.querySelector('kbd')).toHaveTextContent('/')
    fireEvent.focus(input)
    expect(document.querySelector('kbd')).toBeNull()
    fireEvent.blur(input)
    expect(document.querySelector('kbd')).not.toBeNull()
    rerender(<SearchInput value="orc" onChange={() => {}} placeholder="Find" shortcut="/" />)
    expect(document.querySelector('kbd')).toBeNull()
  })
})
