import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import Spinner from './Spinner'
import { SPINNER_ART } from './SpinnerArt'
import type { SpinnerVariant } from './spinnerVariants'

describe('Spinner', () => {
  it('is a loading status on its own', () => {
    render(<Spinner />)
    expect(screen.getByRole('status', { name: 'Loading…' })).toBeInTheDocument()
  })

  it('stays out of the name of a button it sits in', () => {
    render(
      <button>
        <Spinner size={12} /> Save
      </button>
    )
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(screen.getByRole('button')).toHaveAccessibleName('Save')
  })

  it('can be marked decorative by hand', () => {
    const { container } = render(<Spinner decorative />)
    expect(screen.queryByRole('status')).not.toBeInTheDocument()
    expect(container.querySelector('svg')).toHaveAttribute('aria-hidden', 'true')
  })

  it('draws a different picture for every variant', () => {
    const drawings = Object.keys(SPINNER_ART).map((variant) => {
      const { container } = render(<Spinner size={64} variant={variant as SpinnerVariant} />)
      return container.querySelector('svg')?.innerHTML
    })
    expect(new Set(drawings).size).toBe(drawings.length)
  })

  it('falls back to the small book when too small for detail', () => {
    const { container } = render(<Spinner size={20} variant="swords" />)
    expect(container.querySelector('.sp-sword')).toBeNull()
    expect(container.querySelector('.sp-leaf-small')).toBeInTheDocument()
  })

  it("takes the label's colour in a button", () => {
    const { container } = render(
      <button>
        <Spinner size={13} /> Save
      </button>
    )
    expect(container.querySelector('svg')).toHaveClass('spinner-in-control')
  })
})
