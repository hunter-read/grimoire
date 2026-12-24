import { createContext, useContext } from 'react'

/**
 * Whether the sheet is being drawn for paper.
 *
 * On paper there is nothing to press, so buttons, handles and prompts go, a
 * control becomes the text it holds (see PrintControl) and a value that is not
 * there is a blank to write in rather than a dash. The fields read this from
 * context because a layout nests them to any depth.
 */
export const SheetPrintContext = createContext(false)

export const usePrintMode = () => useContext(SheetPrintContext)

/** How many blank rows an empty list gets on paper, to be filled in by hand. */
export const BLANK_ROWS = 3
