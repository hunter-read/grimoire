import { describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import PagePreview from './PagePreview'
import type { Schema } from '../../api'

const src = (resourceType: string, over: Partial<Schema<'CompareItem'>> = {}) => {
  const item = { id: 'x1', filename: 'file', ...over } as Schema<'CompareItem'>
  render(<PagePreview resourceType={resourceType} item={item} page={3} />)
  return screen.getByRole('img', { name: 'file' }).getAttribute('src')
}

describe('PagePreview', () => {
  it('shows the chosen page of a book', () => {
    expect(src('book', { page_count: 9 })).toContain('/books/x1/')
  })

  it('shows the original artwork of a track, not the copy made for lists', () => {
    expect(src('audio')).toBe('/api/audio/x1/artwork')
  })

  it('shows the thumbnail of anything else', () => {
    expect(src('map')).toBe('/api/maps/x1/thumbnail')
  })
})
