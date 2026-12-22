import type { ConnectorConnection, ConnectorInfo } from '../../api/connectors'
import { serverName } from './names'

/** One place an item can be sent: a service, and which of the person's servers for it. */
export interface Destination {
  key: string
  connector: ConnectorInfo
  /** null while the person has no key for this service at all. */
  connection: ConnectorConnection | null
  /**
   * Which server, when the service has more than one to tell apart: '' for
   * this server's own, else the name of one of the person's own. null when
   * the service's name says enough.
   */
  server: string | null
}

/** Every destination among `connectors`: a service with no key yet is one, to say so. */
export function listDestinations(connectors: ConnectorInfo[]): Destination[] {
  const out: Destination[] = []
  for (const connector of connectors) {
    if (connector.connections.length === 0) {
      out.push({ key: `${connector.id}:`, connector, connection: null, server: null })
      continue
    }
    const several = connector.connections.length > 1
    for (const connection of connector.connections) {
      out.push({
        key: `${connector.id}:${connection.id}`,
        connector,
        connection,
        server: several ? (connection.uses_instance ? '' : serverName(connection)) : null,
      })
    }
  }
  return out
}
