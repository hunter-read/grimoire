import type { LayoutTab } from '../LayoutTabs'
import { PRINT_PAGE_CLASS } from './printFit'

/**
 * The pages of a sheet on paper: every one of them, in order, each under its
 * title and starting a printed page.
 */
export default function PrintTabs({ tabs }: { tabs: LayoutTab[] }) {
  return (
    <div className="gc-tabs">
      {tabs.map((tab, index) => (
        <section key={index} className={PRINT_PAGE_CLASS}>
          <h2 className="gc-print-title">{tab.title}</h2>
          {/* The class a sheet's stylesheet lays its pages out by. */}
          <div className="gc-tabpanel">{tab.content}</div>
        </section>
      ))}
    </div>
  )
}
