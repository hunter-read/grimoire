import { Fragment } from 'react'
import { Link } from 'react-router-dom'
import { compendiumEntryPath, type CompendiumRef } from './compendiumPaths'
import type { TextPart } from './entryLinks'

export interface EntryTextProps extends CompendiumRef {
  parts: TextPart[]
}

/** An entry's text, with each entry it names a link to that entry's page. */
export default function EntryText({ parts, systemId, gameType }: EntryTextProps) {
  return (
    <>
      {parts.map(({ text, entry }, index) =>
        entry ? (
          <Link
            key={index}
            to={compendiumEntryPath(
              { systemId, gameType },
              entry.content_type,
              entry.entry_id,
              entry.origin
            )}
            // Underlined, so it is not told from the text around it by color alone.
            style={{ textDecoration: 'underline', textUnderlineOffset: 3 }}
          >
            {text}
          </Link>
        ) : (
          <Fragment key={index}>{text}</Fragment>
        )
      )}
    </>
  )
}
