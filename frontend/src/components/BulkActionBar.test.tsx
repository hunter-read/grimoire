import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act, render, screen, fireEvent, waitFor } from '@testing-library/react'
import BulkActionBar from './BulkActionBar'

describe('BulkActionBar', () => {
  it('applies the typed tags and clears the input', async () => {
    const onApplyTags = vi.fn().mockResolvedValue(undefined)
    render(<BulkActionBar count={2} onApplyTags={onApplyTags} onDone={() => {}} />)
    const input = screen.getByRole('textbox')
    fireEvent.change(input, { target: { value: 'Dungeon, Maps' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(onApplyTags).toHaveBeenCalledWith(['dungeon', 'maps'])
    await waitFor(() => expect(input).toHaveValue(''))
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('shows the error and keeps the typed tags when applying them fails', async () => {
    const onApplyTags = vi.fn().mockRejectedValue(new Error('Tagging failed'))
    render(<BulkActionBar count={2} onApplyTags={onApplyTags} onDone={() => {}} />)
    const input = screen.getByRole('textbox')
    fireEvent.change(input, { target: { value: 'dungeon' } })
    fireEvent.click(screen.getByRole('button', { name: /add tags/i }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Tagging failed')
    expect(input).toHaveValue('dungeon')
  })

  describe('focus', () => {
    beforeEach(() => vi.useFakeTimers())
    afterEach(() => vi.useRealTimers())

    it('puts focus in the tag input when it appears', () => {
      render(<BulkActionBar count={0} onApplyTags={vi.fn()} onDone={() => {}} />)
      act(() => vi.advanceTimersByTime(50))
      expect(screen.getByRole('textbox')).toHaveFocus()
    })

    it('leaves focus alone when the page re-renders it', () => {
      // The views pass a new onApplyTags function on every render.
      const { rerender } = render(
        <>
          <button>Elsewhere</button>
          <BulkActionBar count={0} onApplyTags={vi.fn()} onDone={() => {}} />
        </>
      )
      act(() => vi.advanceTimersByTime(50))
      const elsewhere = screen.getByRole('button', { name: 'Elsewhere' })
      elsewhere.focus()
      rerender(
        <>
          <button>Elsewhere</button>
          <BulkActionBar count={1} onApplyTags={vi.fn()} onDone={() => {}} />
        </>
      )
      act(() => vi.advanceTimersByTime(500))
      expect(elsewhere).toHaveFocus()
    })

    it('leaves focus that moved before the bar took it', () => {
      // On a slow machine the delay can outlast a click into a dialog.
      render(
        <>
          <button>In a dialog</button>
          <BulkActionBar count={0} onApplyTags={vi.fn()} onDone={() => {}} />
        </>
      )
      const moved = screen.getByRole('button', { name: 'In a dialog' })
      moved.focus()
      act(() => vi.advanceTimersByTime(50))
      expect(moved).toHaveFocus()
    })

    it('cancels the pending focus when it goes away', () => {
      const { unmount } = render(
        <BulkActionBar count={0} onApplyTags={vi.fn()} onDone={() => {}} />
      )
      // Other parts of the tree may hold timers of their own; the bar's goes.
      const pending = vi.getTimerCount()
      unmount()
      expect(vi.getTimerCount()).toBe(pending - 1)
    })
  })
})
