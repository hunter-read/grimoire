import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import ReaderSection from './ReaderSection'
import { getUserPrefs, saveUserPref } from '../../hooks/useUserPrefs'
import type { SegmentedOption } from './SegmentedControl'

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string) => k }) }))
vi.mock('../../hooks/useUserPrefs', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../hooks/useUserPrefs')>()
  return {
    ...actual,
    // getWheelAction stays real — its back-compat behaviour is under test.
    getUserPrefs: vi.fn(() => ({})),
    saveUserPref: vi.fn(),
  }
})
// SegmentedControl renders a button per option; keep it real but simple. The
// selected value is exposed so tests can assert what the control reads back.
vi.mock('./SegmentedControl', () => ({
  default: ({
    options,
    value,
    onChange,
    labelledBy,
  }: {
    options: SegmentedOption[]
    value: string
    onChange: (v: string) => void
    labelledBy?: string
  }) => (
    // Keyed by the first option so each control on the page is addressable —
    // the section renders one for reader mode and one for the wheel action.
    // The group keeps the real one's name, so its caption can be checked.
    <div role="radiogroup" aria-labelledby={labelledBy}>
      <span data-testid={`segmented-value-${options[0].value}`}>{value}</span>
      {options.map((o) => (
        <button key={o.value} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  ),
}))

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(getUserPrefs).mockReturnValue({})
})

describe('ReaderSection', () => {
  it('saves the reader mode when an option is picked', async () => {
    render(<ReaderSection />)
    await userEvent.click(screen.getByText('userSettings.reader.spread'))
    expect(saveUserPref).toHaveBeenCalledWith('readerMode', 'spread')
  })

  it('offers all three wheel actions and persists the chosen one', async () => {
    render(<ReaderSection />)
    expect(screen.getByText('userSettings.reader.wheelPage')).toBeInTheDocument()
    expect(screen.getByText('userSettings.reader.wheelNone')).toBeInTheDocument()

    await userEvent.click(screen.getByText('userSettings.reader.wheelZoom'))
    expect(saveUserPref).toHaveBeenCalledWith('wheelAction', 'zoom')
  })

  it('reads back a stored wheelAction', () => {
    vi.mocked(getUserPrefs).mockReturnValue({ wheelAction: 'zoom' })
    render(<ReaderSection />)
    expect(screen.getByTestId('segmented-value-page')).toHaveTextContent('zoom')
  })

  it('reads a legacy wheelNav=false as "none"', () => {
    // The pref used to be a boolean; "off" meant don't page on scroll, which
    // is now the 'none' action rather than a missing preference.
    vi.mocked(getUserPrefs).mockReturnValue({ wheelNav: false })
    render(<ReaderSection />)
    expect(screen.getByTestId('segmented-value-page')).toHaveTextContent('none')
  })

  it('reads a legacy wheelNav=true as the paging default', () => {
    vi.mocked(getUserPrefs).mockReturnValue({ wheelNav: true })
    render(<ReaderSection />)
    expect(screen.getByTestId('segmented-value-page')).toHaveTextContent('page')
  })

  it('offers each choice as a radio group named by its caption', () => {
    render(<ReaderSection />)
    expect(
      screen.getByRole('radiogroup', { name: 'userSettings.reader.defaultViewMode' })
    ).toBeInTheDocument()
    expect(
      screen.getByRole('radiogroup', { name: 'userSettings.reader.scrollWheel' })
    ).toBeInTheDocument()
  })

  describe('keep the screen awake', () => {
    afterEach(() => {
      delete (navigator as unknown as Record<string, unknown>).wakeLock
      vi.unstubAllGlobals()
    })

    it('saves the choice where the browser can keep the screen on', async () => {
      Object.defineProperty(navigator, 'wakeLock', { value: {}, configurable: true })
      vi.stubGlobal('isSecureContext', true)
      render(<ReaderSection />)
      const box = screen.getByRole('checkbox', { name: 'userSettings.reader.keepAwake' })
      expect(box).toBeEnabled()
      expect(screen.getByText('userSettings.reader.keepAwakeHint')).toBeInTheDocument()
      await userEvent.click(box)
      expect(saveUserPref).toHaveBeenCalledWith('keepAwake', true)
    })

    it('is greyed out, with the reason, where it cannot', () => {
      render(<ReaderSection />)
      expect(screen.getByRole('checkbox', { name: 'userSettings.reader.keepAwake' })).toBeDisabled()
      expect(screen.getByText('userSettings.reader.keepAwakeUnsupported')).toBeInTheDocument()
    })
  })
})
