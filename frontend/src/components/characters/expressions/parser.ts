// Turning a formula's text into an AST: the tokeniser and the parser. A
// formula is parsed, never run - a recursive-descent parser produces tagged
// tuples that only evaluator.ts walks.
//
// Mirrors backend/services/characters/expressions/parser.py. Keep the two in step:
// a change here almost always needs the same change there.

import { ExpressionError } from './values'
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
    if (number !== undefined) tokens.push(['num', Number(number)])
    else if (string !== undefined) tokens.push(['str', string.slice(1, -1)])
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

  function parseExpression(): ExprNode {
    const condition = parseOr()
    if (atOp('?')) {
      take()
      const whenTrue = parseExpression()
      expectOp(':')
      return ['cond', condition, whenTrue, parseExpression()]
    }
    return condition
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
      return ['not', parseNot()]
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
      return ['neg', parseUnary()]
    }
    if (atOp('+')) {
      take()
      return parseUnary()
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

export function parse(source: unknown): ExprNode {
  if (typeof source !== 'string' || !source.trim()) {
    throw new ExpressionError('Expression is empty')
  }
  const parser = createParser(tokenise(source))
  const node = parser.parseExpression()
  if (parser.peek()[0] !== 'end') throw new ExpressionError('Unexpected trailing input')
  return node
}
