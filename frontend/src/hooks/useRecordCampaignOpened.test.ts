import { describe, it, expect, vi, beforeEach } from 'vitest'
import { renderHook } from '@testing-library/react'
import { campaigns } from '../api'
import { useRecordCampaignOpened } from './useRecordCampaignOpened'

vi.mock('../api', () => ({ campaigns: { open: vi.fn() } }))

const open = vi.mocked(campaigns.open)

describe('useRecordCampaignOpened', () => {
  beforeEach(() => {
    open.mockReset()
    open.mockResolvedValue(undefined as never)
  })

  it('records each campaign once, however often the page renders', () => {
    const { rerender } = renderHook(({ id }) => useRecordCampaignOpened(id), {
      initialProps: { id: 'c1' },
    })
    rerender({ id: 'c1' })
    expect(open.mock.calls).toEqual([['c1']])
    rerender({ id: 'c2' })
    expect(open.mock.calls).toEqual([['c1'], ['c2']])
  })

  it('waits for a campaign to record', () => {
    renderHook(() => useRecordCampaignOpened(undefined))
    expect(open).not.toHaveBeenCalled()
  })

  it('lets a failure pass', async () => {
    open.mockRejectedValue(new Error('offline'))
    renderHook(() => useRecordCampaignOpened('c1'))
    // An unhandled rejection here would fail the run.
    await Promise.resolve()
    expect(open).toHaveBeenCalledTimes(1)
  })
})
