import { useLocation } from 'react-router-dom'
import PageLoader from './PageLoader'
import { spinnerForPath } from './spinnerVariants'

/** What a route shows while its view's chunk is still downloading. */
export default function RouteFallback() {
  return <PageLoader variant={spinnerForPath(useLocation().pathname)} />
}
