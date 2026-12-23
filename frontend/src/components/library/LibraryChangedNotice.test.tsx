import { describe, it, expect, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'
import LibraryChangedNotice from './LibraryChangedNotice'

describe('LibraryChangedNotice', () => {
  it('says so to a screen reader, and loads the changes when asked', () => {
    const onShow = vi.fn()
    render(<LibraryChangedNotice onShow={onShow} />)
    expect(screen.getByRole('status')).toHaveTextContent('The library has changed')
    fireEvent.click(screen.getByRole('button', { name: 'Show changes' }))
    expect(onShow).toHaveBeenCalledOnce()
  })
})
