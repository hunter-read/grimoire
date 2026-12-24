import { useEffect, useState } from 'react'
import api from '../../api'
import type { Schema } from '../../api'
import type { CoverPickerBook } from './coverPickerUtils'

/**
 * A system's books, to choose a cover from. Null while they load.
 *
 * The systems list and the shelf both load a system without its books, so they
 * are fetched here the first time an editor lands on one that lacks them.
 */
export default function useCoverBooks(system: {
  id: string
  book_count?: number | null
  books?: CoverPickerBook[] | null
}): CoverPickerBook[] | null {
  const { id, books: sent } = system
  // The shelf's system says `books: []` for books it was not asked for.
  const given = sent && (sent.length > 0 || !system.book_count) ? sent : null
  const [books, setBooks] = useState<CoverPickerBook[] | null>(given)

  useEffect(() => {
    let cancelled = false
    if (given) {
      setBooks(given)
      return
    }
    setBooks(null)
    api
      .get(`/systems/${id}`)
      .then((full) => {
        if (!cancelled) setBooks((full as Schema<'SystemDetail'>).books || [])
      })
      .catch(() => {
        if (!cancelled) setBooks([])
      })
    return () => {
      cancelled = true
    }
  }, [id, given])

  return books
}
