// A sheet's stylesheet, rewritten for the print view.
//
// It arrives from the server already checked and scoped under `.gc-sheet`
// (backend/services/characters/styles.py). Three things change for paper:
//
// - The scope becomes `.gc-print-sheet`. The sheet on the page behind the print
//   view has the same stylesheet attached, and the two must not mix.
// - A rule for `input`, `select` or `textarea` also reaches the element that
//   stands in for it (see PrintControl).
// - `@media` conditions on the width are asked of the sheet instead of the
//   window, as a container query. The print view lays the sheet out at a width
//   of its own and scales it to the paper, so neither the screen's width nor
//   the paper's is the one the author's breakpoints are about.

export const PRINT_SCOPE = 'gc-print-sheet'
/** The container the rewritten `@media` rules ask; named in sheetPrint.css. */
export const PRINT_CONTAINER = 'gc-print'

const ALWAYS = '(min-width: 0px)'
const NEVER = '(not (min-width: 0px))'

const GROUP_RULES = new Set(['media', 'supports', 'container', 'layer'])

// Strings, attribute selectors, classes, ids and pseudo-classes are matched so
// they can be stepped over, escapes and all; a bare word is an element's name.
const SELECTOR_TOKENS =
  /"(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|\[[^\]]*\]|[.#:]+(?:\\[\da-f]{1,6}\s?|\\.|[\w\u0080-\uffff-])+|(?:\\[\da-f]{1,6}\s?|\\.|[\w\u0080-\uffff-])+/gi

function rewriteSelector(selector: string): string {
  return selector.replace(SELECTOR_TOKENS, (token) => {
    if (token === '.gc-sheet') return `.${PRINT_SCOPE}`
    // `:is()` counts as its most specific argument, and both are one element
    // name, so the rule keeps exactly the weight it had.
    return /^(input|select|textarea)$/i.test(token)
      ? `:is(${token}, gc-${token.toLowerCase()})`
      : token
  })
}

/** The index just past the block or string opening at `start`. */
function skipPast(css: string, start: number): number {
  const open = css[start]
  if (open === '"' || open === "'") {
    for (let i = start + 1; i < css.length; i += 1) {
      if (css[i] === '\\') i += 1
      else if (css[i] === open) return i + 1
    }
    return css.length
  }
  const close = open === '{' ? '}' : ')'
  let i = start + 1
  while (i < css.length) {
    const char = css[i]
    if (char === close) return i + 1
    if (char === '\\') i += 2
    else if (char === '"' || char === "'" || char === '{' || char === '(') i = skipPast(css, i)
    else i += 1
  }
  return css.length
}

/** Splits on commas that are not inside brackets. */
function splitQueries(list: string): string[] {
  const parts: string[] = []
  let start = 0
  let i = 0
  while (i < list.length) {
    if (list[i] === '(') i = skipPast(list, i)
    else {
      if (list[i] === ',') {
        parts.push(list.slice(start, i))
        start = i + 1
      }
      i += 1
    }
  }
  parts.push(list.slice(start))
  return parts.map((part) => part.trim()).filter(Boolean)
}

// One bracketed media feature as a container condition. Width is asked of the
// sheet; the rest is settled here, since the answer on paper is known.
function rewriteFeature(feature: string, landscape: boolean): string {
  const inner = feature.slice(1, -1)
  // A bracketed group of features, `((min-width: 1px) and (hover))`, and not one
  // whose value calls a function, `(min-width: calc(40em + 1px))`.
  if (/^\s*(?:not\b\s*)?\(/i.test(inner)) return `(${rewriteCondition(inner, landscape)})`
  if (/\bwidth\b/i.test(inner) && !/\bdevice-width\b/i.test(inner)) return feature
  const text = inner.toLowerCase().replace(/\s+/g, '')
  const holds =
    text === `orientation:${landscape ? 'landscape' : 'portrait'}` ||
    text === 'prefers-color-scheme:light' ||
    text === 'prefers-reduced-motion:reduce' ||
    text === 'hover:none' ||
    text === 'pointer:none'
  return holds ? ALWAYS : NEVER
}

function rewriteCondition(condition: string, landscape: boolean): string {
  let out = ''
  let i = 0
  while (i < condition.length) {
    if (condition[i] === '(') {
      const end = skipPast(condition, i)
      out += rewriteFeature(condition.slice(i, end), landscape)
      i = end
    } else {
      out += condition[i]
      i += 1
    }
  }
  return out.trim()
}

/** A media query list as the container condition that holds when it does. */
function containerCondition(list: string, landscape: boolean): string {
  const queries = splitQueries(list).map((query) => {
    const typed = /^(?:(not|only)\s+)?(screen|print|all)\b\s*(?:and\s+)?/i.exec(query)
    if (!typed) return `(${rewriteCondition(query, landscape)})`
    // The print view is print, on the screen as well: it shows what comes out.
    const matches = typed[2].toLowerCase() !== 'screen'
    const rest = rewriteCondition(query.slice(typed[0].length), landscape)
    if (typed[1]?.toLowerCase() === 'not') {
      if (!matches) return ALWAYS
      return rest ? `(not (${rest}))` : NEVER
    }
    if (!matches) return NEVER
    return rest ? `(${rest})` : ALWAYS
  })
  return queries.length ? queries.join(' or ') : ALWAYS
}

/** Rewrites a scoped sheet stylesheet for the print view. */
export function printStylesheet(css: string, landscape = false): string {
  const out: string[] = []
  let start = 0
  let i = 0
  while (i < css.length) {
    const char = css[i]
    if (char === '\\') i += 2
    else if (char === '"' || char === "'" || char === '(') i = skipPast(css, i)
    else if (char === ';') {
      // A statement of its own, `@layer a, b;`.
      out.push(css.slice(start, i + 1).trim())
      i += 1
      start = i
    } else if (char === '{') {
      const end = skipPast(css, i)
      const prelude = css.slice(start, i).trim()
      const body = css.slice(i + 1, end - 1)
      const at = /^@([\w-]+)\s*/.exec(prelude)
      if (!at) out.push(`${rewriteSelector(prelude)} {${body}}`)
      else if (GROUP_RULES.has(at[1].toLowerCase())) {
        const inner = printStylesheet(body, landscape)
        const head =
          at[1].toLowerCase() === 'media'
            ? `@container ${PRINT_CONTAINER} ${containerCondition(prelude.slice(at[0].length), landscape)}`
            : prelude
        out.push(`${head} {\n${inner}\n}`)
      } else out.push(`${prelude} {${body}}`)
      i = end
      start = end
    } else i += 1
  }
  return out.join('\n')
}
