import { useLocation, useParams } from 'react-router-dom'
import SystemDetailView from '../views/SystemDetailView'
import { gameTypeForPath } from '../utils/armory'

/**
 * Remounts SystemDetailView when the system changes, as BookReader does for the
 * reader. Moving between two systems on the same route (a child system's
 * "Back to <container>" link, or a container's child card) otherwise keeps one
 * instance, and with it the last system's search results, restore-on-back
 * flag and other per-visit state. Keyed by the system and its section, so
 * switching between a system's Books and Compendium tabs still keeps the view,
 * but a system moved to the section it belongs to (see SystemDetailView) starts
 * over there - with that section's saved filters and default.
 */
export default function SystemDetailRoute() {
  const { systemId } = useParams()
  const { pathname } = useLocation()
  return <SystemDetailView key={`${gameTypeForPath(pathname)}:${systemId}`} />
}
