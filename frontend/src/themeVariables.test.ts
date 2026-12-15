import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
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
  (path) => [path, readFileSync(fileURLToPath(new URL(path, import.meta.url)), 'utf8')] as const
)
const code = Object.entries(
  import.meta.glob<string>(['./**/*.{ts,tsx}', '!./**/*.test.{ts,tsx}', '!./test/**'], {
    query: '?raw',
    import: 'default',
    eager: true,
  })
)

// A declaration in a stylesheet: `--name:` opening a line or following `{` or
// `;`, so a BEM selector such as `.row--open:hover` is not mistaken for one.
const CSS_DEFINITION = /(?:^|[{;])\s*(--[\w-]+)\s*:/gm
// From code: `style.setProperty('--name', ...)`, or `'--name':` as a key of an
// inline style. A name merely mentioned, as in a comment, does not count.
const CODE_DEFINITION = /setProperty\(\s*['"`](--[\w-]+)['"`]|['"](--[\w-]+)['"]\s*:/g

const defined = new Set<string>()
for (const [, source] of styles) {
  for (const match of source.matchAll(CSS_DEFINITION)) defined.add(match[1])
}
for (const [, source] of code) {
  for (const match of source.matchAll(CODE_DEFINITION)) defined.add(match[1] ?? match[2])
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
