import type { ConnectorConnection } from '../../api/connectors'

/** The host of an address, for naming a server with no name of its own. */
export function hostOf(address: string): string {
  try {
    return new URL(address).host || address
  } catch {
    return address
  }
}

/** What to call one of a person's own servers: its name, else its host. */
export function serverName(connection: Pick<ConnectorConnection, 'label' | 'address'>): string {
  return connection.label || hostOf(connection.address)
}
