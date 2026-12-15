import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, it, expect } from 'vitest'

/**
 * Every `var(--name)` the app reads with no fallback names a variable something
 * defines.
 *
 * A misspelt or invented name - `--accent` where the theme calls its accent
 * `--gold` - is not an error to the browser: the declaration just drops out, so
 * a selected button loses its fill and its text lands dark on dark. Nothing
 * looks broken in code review, so this catches it instead. A `var(--name,
 * fallback)` is left alone: it says what it wants when the name is unset.
 */
// Stylesheets are read from disk: Vitest hands a `?raw` CSS import over empty.
const styles = Object.keys(import.meta.glob('./**/*.css')).map(
  (path) => [path, readFileSync(resolve(process.cwd(), 'src', path), 'utf8')] as const
)
const code = Object.entries(
  import.meta.glob<string>(['./**/*.{ts,tsx}', '!./**/*.test.{ts,tsx}', '!./test/**'], {
    query: '?raw',
    import: 'default',
    eager: true,
  })
)

// `--name:` in a stylesheet, or `'--name'` set from code (an inline style or
// `style.setProperty`).
const defined = new Set<string>()
for (const [, source] of styles) {
  for (const match of source.matchAll(/(--[\w-]+)\s*:/g)) defined.add(match[1])
}
for (const [, source] of code) {
  for (const match of source.matchAll(/['"`](--[\w-]+)['"`]/g)) defined.add(match[1])
}

// `var(--name)` with nothing after the name but the closing bracket.
const BARE_VAR = /var\(\s*(--[\w-]+)\s*\)/g

describe('theme variables', () => {
  it('reads no undefined variable without a fallback', () => {
    const undefinedUses = [...styles, ...code].flatMap(([path, source]) =>
      [...source.matchAll(BARE_VAR)]
        .map((match) => match[1])
        .filter((name) => !defined.has(name))
        .map((name) => `${path.replace(/^\.\//, '')}: ${name}`)
    )
    expect(undefinedUses).toEqual([])
  })

  it('finds the variables the theme defines', () => {
    // A guard that found nothing would pass for the wrong reason.
    expect(defined.has('--gold')).toBe(true)
    expect(defined.has('--on-accent')).toBe(true)
  })
})
