import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'

// The picker has its own tests; here it only needs to report a choice.
vi.mock('../IconPicker', () => ({
  default: ({
    onChange,
    onColorChange,
  }: {
    onChange: (icon: string) => void
    onColorChange: (color: string) => void
  }) => (
    <div>
      <button onClick={() => onChange('dragon')}>pick icon</button>
      <button onClick={() => onColorChange('red')}>pick colour</button>
    </div>
  ),
}))

import type { Schema } from '../../../api'
import WikiPageHeader from './WikiPageHeader'

const page = {
  id: 'p1',
  title: 'Dragons',
  body: 'Listen: [[audio:a1]] and [[audio:a2|Roar]]',
  can_edit: true,
  can_delete: false,
  is_mine: false,
  can_classify: false,
  visibility: 'group',
} as unknown as Schema<'WikiPageDetailOut'>

function setup(over: Partial<Parameters<typeof WikiPageHeader>[0]> = {}) {
  const props = {
    campaign: { id: 'c1' } as unknown as Schema<'CampaignOut'>,
    isOwner: false,
    isMobile: false,
    isSharedCampaign: false,
    page,
    playQueue: vi.fn(),
    onBack: vi.fn(),
    onEdit: vi.fn(),
    onHistory: vi.fn(),
    toggleHidden: vi.fn(),
    handleDelete: vi.fn(),
    changeIcon: vi.fn(),
    changeIconColor: vi.fn(),
    changeVisibility: vi.fn(),
    changeShares: vi.fn(),
    ...over,
  }
  render(<WikiPageHeader {...props} />)
  return props
}

describe('WikiPageHeader', () => {
  beforeEach(() => vi.clearAllMocks())

  it('queues every audio embed in the note for "play all"', () => {
    const { playQueue } = setup()
    fireEvent.click(screen.getByRole('button', { name: /play all/i }))
    expect(playQueue).toHaveBeenCalledWith([{ id: 'a1' }, { id: 'a2' }])
  })

  it("changes the note's icon and tint from the title", () => {
    const { changeIcon, changeIconColor } = setup()
    fireEvent.click(screen.getByText('pick icon'))
    fireEvent.click(screen.getByText('pick colour'))
    expect(changeIcon).toHaveBeenCalledWith('p1', 'dragon')
    expect(changeIconColor).toHaveBeenCalledWith('p1', 'red')
  })

  // The GM stands in for an author who is gone: the server says so with
  // can_classify, though the page isn't theirs.
  it('offers the visibility menu when the server says the viewer may classify', () => {
    setup({
      isSharedCampaign: true,
      isOwner: true,
      page: { ...page, is_mine: false, can_classify: true } as typeof page,
    })
    expect(screen.getByRole('button', { name: 'Change visibility' })).toBeTruthy()
  })

  it('shows only a badge to someone who may not classify the page', () => {
    setup({ isSharedCampaign: true })
    expect(screen.queryByRole('button', { name: 'Change visibility' })).toBeNull()
  })

  it("opens the note's history", () => {
    const { onHistory } = setup()
    fireEvent.click(screen.getByRole('button', { name: 'History' }))
    expect(onHistory).toHaveBeenCalled()
  })

  it('puts the back button beside the actions on mobile', () => {
    const { onBack } = setup({ isMobile: true })
    fireEvent.click(screen.getByRole('button', { name: /pages/i }))
    expect(onBack).toHaveBeenCalled()
  })
})
