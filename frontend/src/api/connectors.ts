/**
 * Connectors: other services (a virtual tabletop, a chat bot) that connector
 * add-ons let Grimoire send maps, tokens, audio, handouts and characters to.
 *
 * Each user saves their own key for a service - for the server's own address,
 * and for any servers of their own - and the server keeps each sealed, only
 * ever reporting its last few characters. Sending goes through the item's
 * own route (`/maps/{id}/send/{connector}` and so on), which `send` picks by
 * kind.
 */
import { client, type BodyOf, type Schema } from './client'

export type ConnectorInfo = Schema<'ConnectorInfo'>
export type ConnectorConnection = Schema<'ConnectorConnectionInfo'>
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
    body: BodyOf<'/connectors/{connector_id}/connections', 'post'>
  ) =>
    client.post('/connectors/{connector_id}/connections', { path: connector(connectorId), body }),
  updateConnection: (
    connectorId: string,
    connectionId: string,
    body: BodyOf<'/connectors/{connector_id}/connections/{connection_id}', 'patch'>
  ) =>
    client.patch('/connectors/{connector_id}/connections/{connection_id}', {
      path: { connector_id: connectorId, connection_id: connectionId },
      body,
    }),
  removeConnection: (connectorId: string, connectionId: string) =>
    client.delete('/connectors/{connector_id}/connections/{connection_id}', {
      path: { connector_id: connectorId, connection_id: connectionId },
    }),
  testConnection: (connectorId: string, connectionId: string) =>
    client.post('/connectors/{connector_id}/connections/{connection_id}/test', {
      path: { connector_id: connectorId, connection_id: connectionId },
    }),
  /** What can be sent into on one of the caller's servers (the server's own by default). */
  targets: (connectorId: string, target: string, connectionId?: string | null) =>
    client.get('/connectors/{connector_id}/targets/{target}', {
      path: { connector_id: connectorId, target },
      query: connectionId ? { connection_id: connectionId } : {},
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
