import Spinner from './Spinner'
import { PAGE_SPINNER_SIZE, type SpinnerVariant } from './spinnerVariants'

/** What a page, or a pane filling one, shows until its data arrives. */
export default function PageLoader({ variant }: { variant?: SpinnerVariant }) {
  return (
    <div style={{ display: 'flex', justifyContent: 'center', padding: 40, margin: 'auto' }}>
      <Spinner size={PAGE_SPINNER_SIZE} variant={variant} />
    </div>
  )
}
