import TextMarkdown from '../../TextMarkdown'
import { isMarkdownField } from '../markdownField'
import type { PrintedGroup } from './entryText'

/** What the character picked, in full, on pages of their own after the sheet. */
export default function PrintEntries({ groups }: { groups: PrintedGroup[] }) {
  return (
    <div className="sheet-print-entries">
      {groups.map((group) => (
        <section key={group.field}>
          <h2>{group.label}</h2>
          {group.entries.map((entry) => (
            <article key={entry.key}>
              <h3>{entry.name}</h3>
              {entry.facts.length ? (
                <p className="sheet-print-facts">
                  {entry.facts.map((fact) => (
                    <span key={fact.label}>
                      <b>{fact.label}</b> {fact.value}
                    </span>
                  ))}
                </p>
              ) : null}
              {entry.texts.map((text) => (
                <div key={text.label} className="sheet-print-text">
                  {/* One text is the description; only several need telling apart. */}
                  {entry.texts.length > 1 ? <b>{text.label}</b> : null}
                  {isMarkdownField(text.definition) ? (
                    <TextMarkdown className="gc-markdown" text={text.value} />
                  ) : (
                    <p style={{ whiteSpace: 'pre-wrap' }}>{text.value}</p>
                  )}
                </div>
              ))}
            </article>
          ))}
        </section>
      ))}
    </div>
  )
}
