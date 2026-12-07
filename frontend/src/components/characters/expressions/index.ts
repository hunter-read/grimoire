// The character sheet formula language, mirroring backend/services/characters/
// expressions/. Both exist on purpose: the server is the authority (it
// validates schemas and computes values on read), and this one recomputes
// locally as you type so a modifier updates the instant its score changes,
// without a round trip per keystroke.
//
// Like the server's, it is a parser and a walker — never `eval`, never `new
// Function`. A schema comes from a stranger, so a formula is data that gets
// interpreted, not code that gets run.
//
// Keep the two in step: a change here almost always needs the same change
// there, and the shared test cases are the check on that.
//
// Split by concern along the same seams as the backend package, module for
// module, so a change to one side finds its twin at once:
//
//   values.ts     <-> values.py     the error, value types, coercion, equality
//   functions.ts  <-> functions.py  the closed FUNCTIONS table
//   each.ts       <-> each.py       per-row forms' row cap and work budget
//   parser.ts     <-> parser.py     tokeniser and parser
//   evaluator.ts  <-> evaluator.py  the AST walker and evaluate()
//   sheet.ts      <-> ../schema/evaluation.py  context, computed values,
//                     validators, visible_if (the server keeps these in its
//                     schema package, not in expressions/)
//
// The server's analysis.py (what a formula reads, for schema validation) has
// no twin here: only the server validates schemas.
//
// This index is the engine's public surface; import from './expressions'.

export { ExpressionError, toNumber } from './values'
export type { ExprContext, ExprValue } from './values'
export { MAX_EACH_ROWS, MAX_EACH_WORK, ROW_NAME } from './each'
export { parse } from './parser'
export type { ExprNode } from './parser'
export { evaluate } from './evaluator'
export {
  OVERRIDES_KEY,
  buildContext,
  computeValues,
  computedOverrides,
  derivedColumns,
  emptyCellFor,
  isEmptyCell,
  isVisible,
  runValidators,
  visibleFields,
} from './sheet'
export type { DerivableColumn, ExpressionDocument } from './sheet'
