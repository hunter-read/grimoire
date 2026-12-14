/** One line of a diff: kept, added in the newer text, or removed from the older. */
export interface DiffLine {
  kind: 'same' | 'add' | 'remove'
  text: string
}

// Lines past which the comparison isn't attempted: the table below has one
// cell per pair of differing lines, so two long, wholly rewritten pages would
// cost tens of megabytes. A wiki page rarely comes near it.
const MAX_CELLS = 4_000_000

/**
 * The line-by-line difference between `before` and `after`: the longest run of
 * lines they share kept in order, everything else removed or added. Null when
 * the texts are too large to compare.
 *
 * Lines both texts open or close with are set aside first, so an edit in the
 * middle of a long page only compares the part that changed.
 */
export function diffLines(before: string, after: string): DiffLine[] | null {
  const a = before.split('\n')
  const b = after.split('\n')
  let start = 0
  while (start < a.length && start < b.length && a[start] === b[start]) start++
  let endA = a.length
  let endB = b.length
  while (endA > start && endB > start && a[endA - 1] === b[endB - 1]) {
    endA--
    endB--
  }
  const n = endA - start
  const m = endB - start
  if (n * m > MAX_CELLS) return null

  // lcs[i][j]: the longest common run of a[start+i..] and b[start+j..].
  const lcs: Uint32Array[] = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1))
  for (let i = n - 1; i >= 0; i--) {
    for (let j = m - 1; j >= 0; j--) {
      lcs[i][j] =
        a[start + i] === b[start + j]
          ? lcs[i + 1][j + 1] + 1
          : Math.max(lcs[i + 1][j], lcs[i][j + 1])
    }
  }

  const out: DiffLine[] = a.slice(0, start).map((text) => ({ kind: 'same', text }))
  let i = 0
  let j = 0
  while (i < n || j < m) {
    if (i < n && j < m && a[start + i] === b[start + j]) {
      out.push({ kind: 'same', text: a[start + i] })
      i++
      j++
    } else if (i < n && (j === m || lcs[i + 1][j] >= lcs[i][j + 1])) {
      // Removals first, so a changed line reads old-then-new.
      out.push({ kind: 'remove', text: a[start + i] })
      i++
    } else {
      out.push({ kind: 'add', text: b[start + j] })
      j++
    }
  }
  for (const text of a.slice(endA)) out.push({ kind: 'same', text })
  return out
}
