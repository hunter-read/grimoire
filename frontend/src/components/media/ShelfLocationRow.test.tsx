import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import ShelfLocationRow from './ShelfLocationRow'

const renderRow = (relativePath: string, systemId?: string | null) =>
  render(
    <MemoryRouter>
      <ShelfLocationRow relativePath={relativePath} systemId={systemId} />
    </MemoryRouter>
  )

describe('ShelfLocationRow', () => {
  it("renders nothing for a file in the gallery's own folder", () => {
    const { container } = renderRow('maps/Swamps/fen.jpg', null)
    expect(container).toBeEmptyDOMElement()
  })

  it('says the file is on a book shelf and links to it', () => {
    renderRow('books/D&D 5e/Maps/cave.png', 'sys-1')
    expect(screen.getByText('Book shelf')).toBeInTheDocument()
    expect(screen.getByText('In books')).toBeInTheDocument()
    expect(screen.getByRole('link', { name: 'Open the shelf' })).toHaveAttribute(
      'href',
      '/library/system/sys-1'
    )
  })

  it('leaves the link out when the system is not known', () => {
    renderRow('armory/40k/Maps/a.png', null)
    expect(screen.getByText('In armory')).toBeInTheDocument()
    expect(screen.queryByRole('link')).toBeNull()
  })
})
