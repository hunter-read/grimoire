import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { fireEvent, render, renderHook, screen } from '@testing-library/react'
import useLeaveGuard, { type LeaveGuard } from './useLeaveGuard'

const ask = vi.fn()

beforeEach(() => {
  ask.mockReset()
  vi.stubGlobal('confirm', ask)
})
afterEach(() => vi.unstubAllGlobals())

const setup = (opts = {}) => {
  const guardRef: { current: LeaveGuard | null } = { current: null }
  const hook = renderHook(() =>
    useLeaveGuard({ dirty: true, ask: true, message: 'Leave?', guardRef, ...opts })
  )
  return { guardRef, ...hook }
}

const unload = () => {
  const e = new Event('beforeunload', { cancelable: true })
  window.dispatchEvent(e)
  return e.defaultPrevented
}

/** Click a link and report whether the click got through to it. */
const follow = (props: React.ComponentProps<'a'>, init = {}) => {
  const clicked = vi.fn((e: React.MouseEvent) => e.preventDefault())
  render(
    <a {...props} onClick={clicked}>
      go
    </a>
  )
  fireEvent.click(screen.getByText('go'), init)
  return clicked.mock.calls.length > 0
}

describe('useLeaveGuard', () => {
  it('warns about closing the tab only while there is something unsaved', () => {
    const { unmount } = setup()
    expect(unload()).toBe(true)
    unmount()
    setup({ dirty: false })
    expect(unload()).toBe(false)
  })

  it('stops a link when the user chooses to stay', () => {
    setup()
    ask.mockReturnValue(false)
    expect(follow({ href: '/library' })).toBe(false)
    expect(ask).toHaveBeenCalledWith('Leave?')
  })

  it('lets a link through when they choose to leave', () => {
    setup()
    ask.mockReturnValue(true)
    expect(follow({ href: '/library' })).toBe(true)
  })

  it('does not ask when leaving loses nothing', () => {
    setup({ ask: false })
    expect(follow({ href: '/library' })).toBe(true)
    expect(ask).not.toHaveBeenCalled()
  })

  it.each([
    ['a new tab', { href: '/library', target: '_blank' }, {}],
    ['a modified click', { href: '/library' }, { ctrlKey: true }],
    ['a download', { href: '/file', download: '' }, {}],
    ['a heading on this page', { href: '#loot' }, {}],
    ['another site, whose unload asks', { href: 'https://example.com/' }, {}],
  ])('leaves %s alone', (_name, props, init) => {
    setup()
    expect(follow(props, init)).toBe(true)
    expect(ask).not.toHaveBeenCalled()
  })

  it('lends the parent its question, until it unmounts', () => {
    const { guardRef, unmount } = setup()
    ask.mockReturnValue(false)
    expect(guardRef.current!()).toBe(false)
    unmount()
    expect(guardRef.current).toBeNull()
  })
})
