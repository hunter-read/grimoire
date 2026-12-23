import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import type { Schema } from '../../api'
import ResourceShareList from './ResourceShareList'

const people = (n: number) =>
  Array.from({ length: n }, (_, i) => ({
    user_id: `p${i}`,
    username: `player${i}`,
    character_name: i === 0 ? 'Vex' : null,
  })) as unknown as Schema<'CampaignMemberOut'>[]

const setup = (count: number, sharedIds: string[] = []) => {
  const onChange = vi.fn()
  const onRowClick = vi.fn()
  render(
    <div onClick={onRowClick}>
      <ResourceShareList
        label="Share the map with"
        members={people(count)}
        sharedIds={sharedIds}
        onChange={onChange}
      />
    </div>
  )
  return { onChange, onRowClick }
}

describe('ResourceShareList', () => {
  it('shares with a player and takes it back, without opening the resource', async () => {
    const { onChange, onRowClick } = setup(3, ['p1'])
    expect(screen.getByRole('group', { name: 'Share the map with' })).toBeInTheDocument()
    await userEvent.click(screen.getByRole('checkbox', { name: 'Vex' }))
    expect(onChange).toHaveBeenLastCalledWith(['p1', 'p0'])
    await userEvent.click(screen.getByRole('checkbox', { name: 'player1' }))
    expect(onChange).toHaveBeenLastCalledWith([])
    expect(onRowClick).not.toHaveBeenCalled()
    expect(screen.queryByRole('textbox')).toBeNull()
  })

  it('is searchable for a large table, keeping those it doesn’t show', async () => {
    const { onChange } = setup(50, ['p2'])
    await userEvent.type(screen.getByRole('textbox', { name: 'Search people…' }), 'player33')
    await userEvent.click(screen.getByRole('checkbox'))
    expect(onChange).toHaveBeenCalledWith(['p2', 'p33'])
  })
})
