import { describe, it, expect, vi } from 'vitest'
import { createEvent, fireEvent, render, screen } from '@testing-library/react'
import TagListButton, { type TagListButtonProps } from './TagListButton'

const tag = { internal: 'city watch', display: 'City Watch', count: 4 }

const onSelect = vi.fn()
const renderButton = (props: Omit<TagListButtonProps, 'onSelect'>) =>
  render(<TagListButton onSelect={onSelect} {...props} />)

describe('TagListButton', () => {
  it('renders the tag label and its count', () => {
    renderButton({ tag, active: false })

    expect(screen.getByText('City Watch')).toBeInTheDocument()
    expect(screen.getByText('4')).toBeInTheDocument()
  })

  it('renders a link to the tag filtered URL', () => {
    renderButton({ tag, active: false })

    const link = screen.getByRole('link')
    expect(link).toHaveAttribute('href', '/tags?tag=city%20watch')
  })

  // Middle-click opens a new tab natively because the component is a real anchor.
  // No JS to test — just verify the anchor has the right href.
  it('is a real anchor so middle click opens a new tab natively', () => {
    renderButton({ tag, active: false })

    const link = screen.getByRole('link')
    expect(link.tagName).toBe('A')
    expect(link).toHaveAttribute('href', '/tags?tag=city%20watch')
  })

  it('selects in place on a plain click, and leaves any other to the browser', () => {
    renderButton({ tag, active: false })
    const link = screen.getByRole('link')
    const click = (init: MouseEventInit) => {
      const event = createEvent.click(link, init)
      // jsdom cannot follow a link: stop it after the component has decided.
      let taken = false
      window.addEventListener(
        'click',
        (e) => {
          taken = e.defaultPrevented
          e.preventDefault()
        },
        { once: true }
      )
      fireEvent(link, event)
      return taken
    }
    expect(click({ button: 0, metaKey: true })).toBe(false)
    expect(click({ button: 0, ctrlKey: true })).toBe(false)
    expect(onSelect).not.toHaveBeenCalled()
    expect(click({ button: 0 })).toBe(true)
    expect(onSelect).toHaveBeenCalledExactlyOnceWith('city watch')
  })

  it('marks the active tag as current', () => {
    renderButton({ tag, active: true })

    expect(screen.getByRole('link')).toHaveAttribute('aria-current', 'true')
  })
})

describe('TagListButton - screen readers', () => {
  it('says what the count counts, and is current only when selected', () => {
    const { unmount } = renderButton({ tag, active: true })
    expect(screen.getByRole('link', { name: /city watch\s*, 4 items/i })).toHaveAttribute(
      'aria-current',
      'true'
    )
    unmount()
    renderButton({ tag, active: false })
    expect(screen.getByRole('link', { name: /city watch/i })).not.toHaveAttribute('aria-current')
  })
})
