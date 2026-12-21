/**
 * Connectors: other services (a virtual tabletop, a chat bot) that connector
 * add-ons let Grimoire send maps, tokens, audio, handouts and characters to.
 *
 * Each user saves their own key for a service; the server keeps it sealed and
 * only ever reports its last few characters. Sending goes through the item's
 * own route (`/maps/{id}/send/{connector}` and so on), which `send` picks by
 * kind.
 */
import { client, type BodyOf, type Schema } from './client'

export type ConnectorInfo = Schema<'ConnectorInfo'>
export type ConnectorSendKind = Schema<'ConnectorSendKind'>
export type ConnectorSendRequest = Schema<'ConnectorSendRequest'>
export type ConnectorSendResult = Schema<'ConnectorSendResult'>
export type TargetOption = Schema<'TargetOption'>
export type SentRecord = Schema<'SentRecord'>

/** What Grimoire can send. Matches the backend's CONTENT_KINDS. */
export type SendKind = 'map' | 'token' | 'audio' | 'handout' | 'character'

/** Where an item lives: its id, and for a handout the campaign it belongs to. */
export interface SendSubject {
  kind: SendKind
  id: string
  campaignId?: string
}

const connector = (connectorId: string) => ({ connector_id: connectorId })

export const connectors = {
  list: () => client.get('/connectors'),
  saveConnection: (
    connectorId: string,
    body: BodyOf<'/connectors/{connector_id}/connection', 'put'>
  ) => client.put('/connectors/{connector_id}/connection', { path: connector(connectorId), body }),
  removeConnection: (connectorId: string) =>
    client.delete('/connectors/{connector_id}/connection', { path: connector(connectorId) }),
  testConnection: (connectorId: string) =>
    client.post('/connectors/{connector_id}/connection/test', { path: connector(connectorId) }),
  targets: (connectorId: string, target: string) =>
    client.get('/connectors/{connector_id}/targets/{target}', {
      path: { connector_id: connectorId, target },
    }),
  updateSettings: (
    connectorId: string,
    body: BodyOf<'/connectors/{connector_id}/settings', 'patch'>
  ) => client.patch('/connectors/{connector_id}/settings', { path: connector(connectorId), body }),
  sent: (kind: SendKind, itemId: string) =>
    client.get('/connectors/sent', { query: { kind, item_id: itemId } }),
  send: (subject: SendSubject, connectorId: string, body: ConnectorSendRequest) => {
    switch (subject.kind) {
      case 'map':
        return client.post('/maps/{map_id}/send/{connector_id}', {
          path: { map_id: subject.id, connector_id: connectorId },
          body,
        })
      case 'token':
        return client.post('/tokens/{token_id}/send/{connector_id}', {
          path: { token_id: subject.id, connector_id: connectorId },
          body,
        })
      case 'audio':
        return client.post('/audio/{audio_id}/send/{connector_id}', {
          path: { audio_id: subject.id, connector_id: connectorId },
          body,
        })
      case 'handout':
        return client.post('/campaigns/{campaign_id}/wiki/{page_id}/send/{connector_id}', {
          path: {
            campaign_id: subject.campaignId ?? '',
            page_id: subject.id,
            connector_id: connectorId,
          },
          body,
        })
      case 'character':
        return client.post('/characters/{character_id}/send/{connector_id}', {
          path: { character_id: subject.id, connector_id: connectorId },
          body,
        })
    }
  },
}
