// Turning a formula's text into an AST: the tokeniser and the parser. A
// formula is parsed, never run - a recursive-descent parser produces tagged
// tuples that only evaluator.ts walks.
//
// Mirrors backend/services/characters/expressions/parser.py. Keep the two in step:
// a change here almost always needs the same change there.

import { ExpressionError, MAX_NUMBER_LENGTH } from './values'
import { FUNCTIONS } from './functions'
import type { FunctionName } from './functions'
import { isEachForm } from './each'
import type { EachForm } from './each'

type Token =
  | ['num', number]
  | ['str', string]
  | ['name', string]
  | ['op', string]
  | ['lit', boolean | null]
  | ['end', null]

type ComparisonOp = '==' | '!=' | '<' | '<=' | '>' | '>='
type ArithmeticOp = '+' | '-' | '*' | '/' | '%'

/** A parsed formula: a tagged tuple per node kind. */
export type ExprNode =
  | ['const', number | string | boolean | null]
  | ['name', string[]]
  | ['neg', ExprNode]
  | ['not', ExprNode]
  | ['and', ExprNode, ExprNode]
  | ['or', ExprNode, ExprNode]
  | ['cond', ExprNode, ExprNode, ExprNode]
  | ['compare', ComparisonOp, ExprNode, ExprNode]
  | ['binary', ArithmeticOp, ExprNode, ExprNode]
  | ['call', FunctionName, ExprNode[]]
  | ['each', EachForm, ExprNode[]]

// How deeply parentheses, calls, conditionals and unary operators may nest.
export const MAX_EXPRESSION_DEPTH = 64

// The longest expression parsed, in characters.
export const MAX_EXPRESSION_LENGTH = 20_000

// How many parsed formulas are kept, and how many characters of formula text
// between them. A sheet's computed values run in repeated passes and again on
// every keystroke, so the same text is parsed over and over. The character
// budget bounds memory; see PARSE_CACHE_ENTRIES / PARSE_CACHE_CHARACTERS in
// parser.py, which these mirror.
export const PARSE_CACHE_ENTRIES = 16_384
export const PARSE_CACHE_CHARACTERS = 250_000

const TOKEN_RE =
  /\s+|(\d+\.\d+|\d+)|('[^']*'|"[^"]*")|([A-Za-z_][A-Za-z0-9_]*)|(<=|>=|==|!=|&&|\|\||[-+*/%<>(),?:.])/y

const WORD_OPS: Record<string, string> = { and: '&&', or: '||', not: 'not' }
const KEYWORDS: Record<string, boolean | null> = { true: true, false: false, null: null }
const COMPARISONS = new Set<string>(['==', '!=', '<', '<=', '>', '>='])

function tokenise(source: string): Token[] {
  const tokens: Token[] = []
  TOKEN_RE.lastIndex = 0
  let pos = 0
  while (pos < source.length) {
    TOKEN_RE.lastIndex = pos
    const match = TOKEN_RE.exec(source)
    if (!match) throw new ExpressionError(`Unexpected character at ${pos}`)
    pos = TOKEN_RE.lastIndex
    const [, number, string, name, op] = match
    if (number !== undefined) {
      if (number.length > MAX_NUMBER_LENGTH) {
        throw new ExpressionError(`Number at ${match.index} is too long`)
      }
      tokens.push(['num', Number(number)])
    } else if (string !== undefined) tokens.push(['str', string.slice(1, -1)])
    else if (name !== undefined) {
      const lowered = name.toLowerCase()
      if (lowered in WORD_OPS) tokens.push(['op', WORD_OPS[lowered]])
      else if (lowered in KEYWORDS) tokens.push(['lit', KEYWORDS[lowered]])
      else tokens.push(['name', name])
    } else if (op !== undefined) tokens.push(['op', op])
    // else: whitespace, skipped
  }
  tokens.push(['end', null])
  return tokens
}

// --- parser ---------------------------------------------------------------

function createParser(tokens: Token[]) {
  let pos = 0
  let depth = 0
  // Count one level of nesting, refusing past MAX_EXPRESSION_DEPTH. The same
  // places count as on the server, so a formula fails the same way on both.
  const nested = <T>(parseInner: () => T): T => {
    depth += 1
    if (depth > MAX_EXPRESSION_DEPTH) {
      throw new ExpressionError(
        `Expression is nested more than ${MAX_EXPRESSION_DEPTH} levels deep`
      )
    }
    try {
      return parseInner()
    } finally {
      depth -= 1
    }
  }
  const peek = (): Token => tokens[pos]
  const take = (): Token => tokens[pos++]
  const atOp = (...ops: string[]): boolean => {
    const [kind, value] = peek()
    return kind === 'op' && ops.includes(value)
  }
  const expectOp = (op: string): void => {
    const [kind, value] = take()
    if (kind !== 'op' || value !== op) throw new ExpressionError(`Expected ${op}`)
  }

  // Every nested sub-expression (parentheses, call arguments, conditional
  // branches) comes back through here, so this is where depth is counted.
  function parseExpression(): ExprNode {
    return nested(() => {
      const condition = parseOr()
      if (atOp('?')) {
        take()
        const whenTrue = parseExpression()
        expectOp(':')
        return ['cond', condition, whenTrue, parseExpression()] as ExprNode
      }
      return condition
    })
  }

  function parseOr(): ExprNode {
    let node = parseAnd()
    while (atOp('||')) {
      take()
      node = ['or', node, parseAnd()]
    }
    return node
  }

  function parseAnd(): ExprNode {
    let node = parseNot()
    while (atOp('&&')) {
      take()
      node = ['and', node, parseNot()]
    }
    return node
  }

  function parseNot(): ExprNode {
    if (atOp('not')) {
      take()
      return nested(() => ['not', parseNot()] as ExprNode)
    }
    return parseComparison()
  }

  function parseComparison(): ExprNode {
    let node = parseAdditive()
    while (peek()[0] === 'op' && COMPARISONS.has(peek()[1] as string)) {
      const [, op] = take()
      node = ['compare', op as ComparisonOp, node, parseAdditive()]
    }
    return node
  }

  function parseAdditive(): ExprNode {
    let node = parseMultiplicative()
    while (atOp('+', '-')) {
      const [, op] = take()
      node = ['binary', op as ArithmeticOp, node, parseMultiplicative()]
    }
    return node
  }

  function parseMultiplicative(): ExprNode {
    let node = parseUnary()
    while (atOp('*', '/', '%')) {
      const [, op] = take()
      node = ['binary', op as ArithmeticOp, node, parseUnary()]
    }
    return node
  }

  function parseUnary(): ExprNode {
    if (atOp('-')) {
      take()
      return nested(() => ['neg', parseUnary()] as ExprNode)
    }
    if (atOp('+')) {
      take()
      return nested(parseUnary)
    }
    return parsePrimary()
  }

  function parsePrimary(): ExprNode {
    const [kind, value] = take()

    if (kind === 'num' || kind === 'str' || kind === 'lit') return ['const', value]

    if (kind === 'op' && value === '(') {
      const node = parseExpression()
      expectOp(')')
      return node
    }

    if (kind === 'name') {
      if (atOp('(')) {
        take()
        const args: ExprNode[] = []
        if (!atOp(')')) {
          args.push(parseExpression())
          while (atOp(',')) {
            take()
            args.push(parseExpression())
          }
        }
        expectOp(')')
        const fn = value.toLowerCase()
        if (isEachForm(fn)) return ['each', fn, args]
        if (!Object.prototype.hasOwnProperty.call(FUNCTIONS, fn)) {
          throw new ExpressionError(`Unknown function ${value}`)
        }
        return ['call', fn as FunctionName, args]
      }
      // A dotted path reads a key out of a nested value. It is a path, not
      // property access: the walker only ever indexes plain objects, so
      // `x.constructor` resolves to 0 rather than reaching a JS internal.
      const path: string[] = [value]
      while (atOp('.')) {
        take()
        const [nextKind, nextValue] = take()
        if (nextKind !== 'name') throw new ExpressionError("Expected a name after '.'")
        path.push(nextValue)
      }
      return ['name', path]
    }

    throw new ExpressionError(`Unexpected ${value} in expression`)
  }

  return { parseExpression, peek }
}

function parseText(source: string): ExprNode {
  const parser = createParser(tokenise(source))
  const node = parser.parseExpression()
  if (parser.peek()[0] !== 'end') throw new ExpressionError('Unexpected trailing input')
  return node
}

// A formula that does not parse is kept as its error message, so it is not
// re-parsed either; a fresh ExpressionError is thrown each time.
type CachedParse = { node: ExprNode } | { error: string }

/** Parsed formulas by their text, least recently used dropped first. */
export class ParseCache {
  private readonly entries = new Map<string, CachedParse>()
  characters = 0

  constructor(
    readonly maxEntries: number,
    readonly maxCharacters: number
  ) {}

  get size(): number {
    return this.entries.size
  }

  get(source: string): CachedParse | undefined {
    const found = this.entries.get(source)
    if (found !== undefined) {
      // A Map keeps insertion order: re-inserting marks it most recent.
      this.entries.delete(source)
      this.entries.set(source, found)
    }
    return found
  }

  put(source: string, parsed: CachedParse): void {
    if (this.entries.has(source)) return
    this.entries.set(source, parsed)
    this.characters += source.length
    while (
      this.entries.size > this.maxEntries ||
      (this.characters > this.maxCharacters && this.entries.size > 1)
    ) {
      const oldest = this.entries.keys().next().value as string
      this.entries.delete(oldest)
      this.characters -= oldest.length
    }
  }

  clear(): void {
    this.entries.clear()
    this.characters = 0
  }
}

let parseCache = new ParseCache(PARSE_CACHE_ENTRIES, PARSE_CACHE_CHARACTERS)

/** Swap the cache parse() uses, returning the one it replaced. For tests. */
export function setParseCache(cache: ParseCache): ParseCache {
  const previous = parseCache
  parseCache = cache
  return previous
}

// The AST is cached by the formula's text and the same object is handed to
// every caller, so nothing may change it in place: the evaluator only reads it.
export function parse(source: unknown): ExprNode {
  if (typeof source !== 'string' || !source.trim()) {
    throw new ExpressionError('Expression is empty')
  }
  if (source.length > MAX_EXPRESSION_LENGTH) {
    throw new ExpressionError(`Expression is longer than ${MAX_EXPRESSION_LENGTH} characters`)
  }
  let cached = parseCache.get(source)
  if (cached === undefined) {
    try {
      cached = { node: parseText(source) }
    } catch (error) {
      if (!(error instanceof ExpressionError)) throw error
      cached = { error: error.message }
    }
    parseCache.put(source, cached)
  }
  if ('error' in cached) throw new ExpressionError(cached.error)
  return cached.node
}
