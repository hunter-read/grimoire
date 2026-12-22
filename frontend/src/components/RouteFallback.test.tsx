import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import RouteFallback from './RouteFallback'

describe('RouteFallback', () => {
  it('shows the drawing for the page being opened', () => {
    render(
      <MemoryRouter initialEntries={['/armory']}>
        <RouteFallback />
      </MemoryRouter>
    )
    expect(
      screen.getByRole('status', { name: 'Loading…' }).querySelectorAll('.sp-sword')
    ).toHaveLength(2)
  })
})
