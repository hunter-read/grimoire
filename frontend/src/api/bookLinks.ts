/**
 * A book shown on more shelves than its own (issue #446): the systems it is
 * linked onto besides the one its folder gives it, each with the category it
 * stands under there (null for the book's own, issue #1062). Each call answers
 * with the book's links as they now stand.
 */
import { client } from './client'

const book = (bookId: string) => ({ book_id: bookId })

export const bookLinks = {
  list: (bookId: string) => client.get('/books/{book_id}/systems', { path: book(bookId) }),
  add: (bookId: string, systemId: string) =>
    client.post('/books/{book_id}/systems', { path: book(bookId), body: { system_id: systemId } }),
  setCategory: (bookId: string, systemId: string, category: string | null) =>
    client.patch('/books/{book_id}/systems/{system_id}', {
      path: { ...book(bookId), system_id: systemId },
      body: { category },
    }),
  remove: (bookId: string, systemId: string) =>
    client.delete('/books/{book_id}/systems/{system_id}', {
      path: { ...book(bookId), system_id: systemId },
    }),
}
