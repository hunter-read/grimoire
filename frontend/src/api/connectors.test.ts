import { beforeEach, describe, expect, it, vi } from 'vitest'
import { connectors } from './connectors'

const client = vi.hoisted(() => ({
  get: vi.fn(() => Promise.resolve({})),
  post: vi.fn(() => Promise.resolve({})),
  put: vi.fn(() => Promise.resolve({})),
  patch: vi.fn(() => Promise.resolve({})),
  delete: vi.fn(() => Promise.resolve({})),
}))
vi.mock('./client', () => ({ client }))

beforeEach(() => vi.clearAllMocks())

describe('connectors', () => {
  it('manages connections', async () => {
    await connectors.list()
    expect(client.get).toHaveBeenCalledWith('/connectors')
    await connectors.saveConnection('cozy', { key: 'k', address: null })
    expect(client.put).toHaveBeenCalledWith('/connectors/{connector_id}/connection', {
      path: { connector_id: 'cozy' },
      body: { key: 'k', address: null },
    })
    await connectors.removeConnection('cozy')
    expect(client.delete).toHaveBeenCalledWith('/connectors/{connector_id}/connection', {
      path: { connector_id: 'cozy' },
    })
    await connectors.testConnection('cozy')
    expect(client.post).toHaveBeenCalledWith('/connectors/{connector_id}/connection/test', {
      path: { connector_id: 'cozy' },
    })
    await connectors.targets('cozy', 'campaign')
    expect(client.get).toHaveBeenCalledWith('/connectors/{connector_id}/targets/{target}', {
      path: { connector_id: 'cozy', target: 'campaign' },
    })
    await connectors.updateSettings('cozy', { allow_user_addresses: false })
    expect(client.patch).toHaveBeenCalledWith('/connectors/{connector_id}/settings', {
      path: { connector_id: 'cozy' },
      body: { allow_user_addresses: false },
    })
    await connectors.sent('map', 'm1')
    expect(client.get).toHaveBeenCalledWith('/connectors/sent', {
      query: { kind: 'map', item_id: 'm1' },
    })
  })

  it.each([
    ['map', '/maps/{map_id}/send/{connector_id}', { map_id: 'x', connector_id: 'cozy' }],
    ['token', '/tokens/{token_id}/send/{connector_id}', { token_id: 'x', connector_id: 'cozy' }],
    ['audio', '/audio/{audio_id}/send/{connector_id}', { audio_id: 'x', connector_id: 'cozy' }],
    [
      'character',
      '/characters/{character_id}/send/{connector_id}',
      { character_id: 'x', connector_id: 'cozy' },
    ],
  ] as const)('sends a %s through its own route', async (kind, path, params) => {
    const body = { targets: {}, options: {} }
    await connectors.send({ kind, id: 'x' }, 'cozy', body)
    expect(client.post).toHaveBeenCalledWith(path, { path: params, body })
  })

  it('sends a handout through its campaign', async () => {
    const body = { targets: { gm_campaign: 'c' }, options: {} }
    await connectors.send({ kind: 'handout', id: 'p1', campaignId: 'camp' }, 'cozy', body)
    expect(client.post).toHaveBeenCalledWith(
      '/campaigns/{campaign_id}/wiki/{page_id}/send/{connector_id}',
      { path: { campaign_id: 'camp', page_id: 'p1', connector_id: 'cozy' }, body }
    )
  })
})
