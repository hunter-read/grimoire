import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import ShelfBadge from './ShelfBadge'

describe('ShelfBadge', () => {
  it('names the books shelf and explains it on hover', () => {
    render(<ShelfBadge shelf="books" />)
    const badge = screen.getByText('In books')
    expect(badge).toHaveAttribute('title', expect.stringContaining('books/'))
  })

  it('names the armory shelf, compact', () => {
    render(<ShelfBadge shelf="armory" compact />)
    const badge = screen.getByText('In armory')
    expect(badge.style.fontSize).toBe('10px')
    expect(badge).toHaveAttribute('title', expect.stringContaining('armory/'))
  })
})
