import { beforeEach, describe, expect, it, vi } from 'vitest'
import { BULK_BATCH_SIZE, bulk, inBulkBatches, mergeBulkAnswers } from './library'

const client = vi.hoisted(() => ({
  get: vi.fn(),
  post: vi.fn(),
  put: vi.fn(),
  patch: vi.fn(),
  delete: vi.fn(),
}))
vi.mock('./client', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./client')>()),
  client,
}))

const ids = (n: number) => Array.from({ length: n }, (_, i) => `id${i}`)

// Each batch answers for exactly the ids it was sent, as the server does.
function answerPerBatch() {
  client.post.mockImplementation((_path: string, { body }: { body: Record<string, unknown> }) => {
    const sent = ((body.ids || body.items || body.folders) as unknown[]).map((x) =>
      typeof x === 'string'
        ? x
        : (x as { id?: string; path?: string }).id || (x as { path: string }).path
    )
    return Promise.resolve({
      updated: sent,
      errors: [],
      tags: Object.fromEntries(sent.map((id) => [id, ['t']])),
    })
  })
}

beforeEach(() => vi.clearAllMocks())

describe('bulk writes in batches', () => {
  it('sends a selection within the limit as one request', async () => {
    answerPerBatch()
    await bulk.addTags('system', ids(BULK_BATCH_SIZE), ['t'])
    expect(client.post).toHaveBeenCalledTimes(1)
  })

  it('splits a larger selection, in order, and answers as one call', async () => {
    answerPerBatch()
    const all = ids(BULK_BATCH_SIZE * 2 + 5)
    const answer = await bulk.addTags('system', all, ['t'])
    const sent = client.post.mock.calls.map(([, { body }]) => (body as { ids: string[] }).ids)
    expect(sent.map((batch) => batch.length)).toEqual([BULK_BATCH_SIZE, BULK_BATCH_SIZE, 5])
    expect(sent.flat()).toEqual(all)
    // Every batch had the same tags to add.
    expect(
      client.post.mock.calls.every(([, { body }]) => (body as { tags: string[] }).tags[0] === 't')
    ).toBe(true)
    expect(answer.updated).toEqual(all)
    expect(Object.keys(answer.tags)).toHaveLength(all.length)
  })

  it('splits field edits and folder tags the same way', async () => {
    answerPerBatch()
    const items = ids(BULK_BATCH_SIZE + 1).map((id) => ({ id, description: 'Whole' }))
    const answer = await bulk.update('system', items)
    expect(client.post).toHaveBeenCalledTimes(2)
    expect(answer.updated).toHaveLength(BULK_BATCH_SIZE + 1)

    client.post.mockClear()
    const folders = ids(BULK_BATCH_SIZE + 1).map((path) => ({ path, tags: ['t'] }))
    await bulk.setFolderTags('map', folders)
    expect(client.post).toHaveBeenCalledTimes(2)
  })

  it("joins every batch's errors", async () => {
    client.post
      .mockResolvedValueOnce({ updated: ['a'], errors: [{ id: 'b', detail: 'Name taken' }] })
      .mockResolvedValueOnce({ updated: [], errors: [{ id: 'c', detail: 'Not found' }] })
    const items = ids(BULK_BATCH_SIZE + 1).map((id) => ({ id }))
    const answer = await bulk.update('system', items)
    expect(answer.errors).toEqual([
      { id: 'b', detail: 'Name taken' },
      { id: 'c', detail: 'Not found' },
    ])
  })

  it('stops at a batch that fails, and says so', async () => {
    client.post
      .mockResolvedValueOnce({ updated: [], errors: [] })
      .mockRejectedValueOnce(new Error('offline'))
    const items = ids(BULK_BATCH_SIZE * 3).map((id) => ({ id }))
    await expect(bulk.update('system', items)).rejects.toThrow('offline')
    // The third batch is not sent after the second failed.
    expect(client.post).toHaveBeenCalledTimes(2)
  })
})

describe('the batching helpers', () => {
  it('still sends an empty list once, for the server to answer as before', async () => {
    const send = vi.fn(() => Promise.resolve({ updated: [] }))
    await inBulkBatches([], send)
    expect(send).toHaveBeenCalledWith([])
  })

  it('merges lists, maps and plain values', () => {
    expect(
      mergeBulkAnswers([
        { updated: ['a'], tags: { a: ['x'] }, note: 'first' },
        { updated: ['b'], tags: { b: ['y'] }, note: 'last' },
      ])
    ).toEqual({ updated: ['a', 'b'], tags: { a: ['x'], b: ['y'] }, note: 'last' })
  })
})
