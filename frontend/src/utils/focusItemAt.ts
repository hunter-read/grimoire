// How many frames to wait for a windowed grid to draw the cell.
const MAX_FRAMES = 30

/**
 * Focus the card at whole-list position `offset` (0-based) once a windowed
 * grid has drawn it.
 *
 * The cell is found by its `aria-posinset`, inside `container`, and focus goes
 * to its first link or button - the card's own control - so a keyboard user
 * carries on from the card the letter rail jumped to and a screen reader
 * announces it. A jump to a row that is not mounted yet has to wait for the
 * grid to scroll there and render it, so this looks again each frame for a
 * short while.
 */
export default function focusItemAt(container: HTMLElement | null, offset: number): void {
  let tries = 0
  const tick = () => {
    const cell = container?.querySelector(`[aria-posinset="${offset + 1}"]`)
    const target = cell?.querySelector<HTMLElement>('a[href], button')
    if (target) target.focus({ preventScroll: true })
    else if (tries++ < MAX_FRAMES) requestAnimationFrame(tick)
  }
  requestAnimationFrame(tick)
}
