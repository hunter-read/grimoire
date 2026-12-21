import type { TFunction } from 'i18next'
import { describe, expect, it } from 'vitest'
import type { Schema } from '../../api'
import { deletedFlash } from './fileManagerHelpers'

const t = ((key: string, opts?: Record<string, unknown>) =>
  opts ? `${key} ${JSON.stringify(opts)}` : key) as unknown as TFunction

const file = { name: 'book.pdf', path: 'books/X/book.pdf', is_dir: false } as Schema<'BrowseEntry'>

describe('deletedFlash', () => {
  it('confirms a delete that removed everything', () => {
    const flash = deletedFlash({ path: file.path, files: 1, leftover: false }, file, t)
    expect(flash.tone).toBe('ok')
    expect(flash.text).toContain('files.fileDeleted')
    expect(flash.text).not.toContain('files.deleteLeftover')
  })

  it('warns when part of what it deleted is left on disk', () => {
    const flash = deletedFlash({ path: file.path, files: 1, leftover: true }, file, t)
    expect(flash.tone).toBe('warn')
    expect(flash.text).toContain('files.fileDeleted')
    expect(flash.text).toContain('files.deleteLeftover')
  })
})
