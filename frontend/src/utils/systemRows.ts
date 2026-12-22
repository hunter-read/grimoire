import type { Schema } from '../api'

type SystemSummary = Schema<'SystemSummary'>

/**
 * A system as the Library lists it: the fields a card shows, sorts and filters
 * by. A whole `SystemSummary` is one too, so a card takes either.
 */
export type SystemRow = Pick<
  SystemSummary,
  | 'id'
  | 'name'
  | 'description'
  | 'tags'
  | 'genres'
  | 'dice_materials'
  | 'system_family'
  | 'parent_system'
  | 'edition'
  | 'year'
  | 'book_count'
  | 'total_page_count'
  | 'collection_book_count'
  | 'collection_page_count'
  | 'cover_book_id'
  | 'has_cover'
  | 'is_explicit'
  | 'is_system_agnostic'
  | 'is_one_page'
  | 'container_kind'
  | 'parent_id'
  | 'parent_is_one_page'
  | 'child_count'
> & { publishers: Pick<Schema<'PublisherRef'>, 'name'>[] }

// What `GET /systems?fields=card` leaves out of a row that has nothing in it.
const BLANK: Omit<SystemRow, 'id' | 'name'> = {
  description: '',
  publishers: [],
  tags: [],
  genres: [],
  dice_materials: [],
  system_family: '',
  parent_system: '',
  edition: '',
  year: null,
  book_count: 0,
  total_page_count: 0,
  collection_book_count: 0,
  collection_page_count: 0,
  cover_book_id: null,
  has_cover: false,
  is_explicit: false,
  is_system_agnostic: false,
  is_one_page: false,
  container_kind: '',
  parent_id: null,
  parent_is_one_page: false,
  child_count: 0,
}

/** The rows of `GET /systems?fields=card`, with their empty fields put back. */
export function fillSystemRows(rows: Partial<SystemRow>[]): SystemRow[] {
  return rows.map((row) => ({ ...BLANK, ...row }) as SystemRow)
}
