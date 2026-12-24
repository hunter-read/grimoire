import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useTranslation } from 'react-i18next'
import useDialogFocus from '../../../hooks/useDialogFocus'
import CharacterSheet from '../CharacterSheet'
import type { SheetDocument } from '../LayoutRenderer'
import useSheetValues from '../useSheetValues'
import { hiddenFields } from '../validatorVisibility'
import PrintEntries from './PrintEntries'
import PrintHeading from './PrintHeading'
import PrintOptionsBar from './PrintOptionsBar'
import { printedEntries } from './entryText'
import { fitSheet } from './printFit'
import { SheetPrintContext } from './printMode'
import { loadPrintOptions, MARGIN, pageBox, pageRule, savePrintOptions } from './printOptions'
import type { PrintOptions } from './printOptions'
import { PRINT_SCOPE, printStylesheet } from './printStylesheet'
import './sheetPrint.css'

interface Props {
  /** The character's name, which a saved PDF is called. */
  name: string
  sheetName: string
  document: SheetDocument
  data?: Record<string, unknown>
  entries: Record<string, unknown>
  schemaId?: string
  onClose: () => void
}

/** How long a picture that never arrives can hold up the print dialog. */
const PICTURE_WAIT_MS = 8000

/** Resolves once every picture has loaded, or failed to. */
function picturesLoaded(root: HTMLElement): Promise<unknown> {
  const waiting = Array.from(root.querySelectorAll('img')).filter((image) => !image.complete)
  return Promise.all(
    waiting.map(
      (image) =>
        new Promise((resolve) => {
          image.addEventListener('load', resolve, { once: true })
          image.addEventListener('error', resolve, { once: true })
        })
    )
  )
}

/**
 * The sheet on paper: a preview over the page, and the browser's own print
 * dialog behind a button, which also saves a PDF.
 *
 * It is the same sheet, drawn by the same renderer in print mode
 * (`SheetPrintContext`) from the values on the screen, so an edit still on its
 * way to the server is printed too. What makes any sheet fit either way up is
 * that it is laid out at a width of its own and scaled to the page; see
 * printFit.ts for the scaling, printStylesheet.ts for the sheet's own CSS and
 * sheetPrint.css for the paper.
 *
 * Everything outside this view is hidden from print while it is open, which is
 * why it is portalled out of the app's root.
 */
export default function SheetPrintView({
  name,
  sheetName,
  document: schemaDocument,
  data,
  entries,
  schemaId,
  onClose,
}: Props) {
  const { t } = useTranslation()
  const [options, setOptions] = useState(loadPrintOptions)
  const [busy, setBusy] = useState(false)
  const [previewZoom, setPreviewZoom] = useState(1)
  const viewRef = useRef<HTMLDivElement>(null)
  const deskRef = useRef<HTMLDivElement>(null)
  const fitRef = useRef<HTMLDivElement>(null)
  useDialogFocus(viewRef, { onClose })

  const page = useMemo(() => pageBox(options), [options])
  const landscape = options.orientation === 'landscape'
  const printDocument = useMemo(
    () => ({
      ...schemaDocument,
      styles_css: printStylesheet(schemaDocument.styles_css || '', landscape),
    }),
    [schemaDocument, landscape]
  )

  const { context } = useSheetValues(schemaDocument, data, entries)
  const groups = useMemo(
    () =>
      printedEntries(
        schemaDocument,
        data,
        entries,
        hiddenFields(schemaDocument, schemaDocument, context)
      ),
    [schemaDocument, data, entries, context]
  )

  const fit = useCallback(() => {
    if (fitRef.current) fitSheet(fitRef.current, page, options.scale)
  }, [page, options.scale])

  // Fitted before it is painted, and again once the fonts and pictures that
  // change its height are in. The stylesheet is attached by an effect of the
  // sheet's own, which has run by the time the first of these comes round.
  useEffect(() => {
    let live = true
    fit()
    const again = () => {
      if (live) fit()
    }
    void window.document.fonts?.ready.then(again)
    if (fitRef.current) void picturesLoaded(fitRef.current).then(again)
    return () => {
      live = false
    }
  }, [fit, printDocument, data])

  // The preview shrinks to the window it is in; only the preview does.
  useLayoutEffect(() => {
    const measure = () => {
      const room = (deskRef.current?.clientWidth || 0) - 32
      const paper = (page.paperWidth * 96) / 25.4
      setPreviewZoom(room > 0 ? Math.min(1, room / paper) : 1)
    }
    measure()
    window.addEventListener('resize', measure)
    return () => window.removeEventListener('resize', measure)
  }, [page])

  // The paper's size and margins, for as long as this is what prints.
  useEffect(() => {
    const style = window.document.createElement('style')
    style.setAttribute('data-sheet-print', '')
    style.textContent = pageRule(options, name)
    window.document.head.appendChild(style)
    return () => style.remove()
  }, [options, name])

  useEffect(() => {
    // Hides the app from print; see sheetPrint.css.
    const root = window.document.documentElement
    root.classList.add('sheet-printing')
    return () => root.classList.remove('sheet-printing')
  }, [])

  // A PDF saved from the print dialog is named after the page's title.
  useEffect(() => {
    const title = window.document.title
    window.document.title = name
    return () => {
      window.document.title = title
    }
  }, [name])

  const change = (patch: Partial<PrintOptions>) => {
    const next = { ...options, ...patch }
    setOptions(next)
    savePrintOptions(next)
  }

  const print = async () => {
    if (busy) return
    setBusy(true)
    if (deskRef.current) {
      await Promise.race([
        picturesLoaded(deskRef.current),
        new Promise((resolve) => setTimeout(resolve, PICTURE_WAIT_MS)),
      ])
    }
    // Closed while it waited: the page behind is not what was to be printed.
    if (!viewRef.current) return
    setBusy(false)
    fit()
    window.print()
  }

  const hasLayout = Array.isArray(schemaDocument.layout_ast) && schemaDocument.layout_ast.length > 0

  return createPortal(
    <div
      ref={viewRef}
      className="sheet-print"
      role="dialog"
      aria-modal="true"
      aria-label={t('characters.printTitle')}
      tabIndex={-1}
    >
      <PrintOptionsBar
        options={options}
        onChange={change}
        hasEntries={groups.length > 0}
        busy={busy}
        onPrint={() => void print()}
        onClose={onClose}
      />
      <div ref={deskRef} className="sheet-print-desk">
        <div
          className="sheet-print-paper"
          // A picture of the sheet, not a second one to fill in.
          inert
          style={{
            width: `${page.paperWidth}mm`,
            minHeight: `${page.paperHeight}mm`,
            padding: `${MARGIN}mm`,
            zoom: previewZoom,
          }}
        >
          <SheetPrintContext.Provider value={true}>
            <div ref={fitRef} className="sheet-print-fit">
              {hasLayout ? null : <PrintHeading name={name} sheetName={sheetName} />}
              <CharacterSheet
                document={printDocument}
                data={data}
                entries={entries}
                schemaId={schemaId}
                scope={PRINT_SCOPE}
              />
            </div>
            {options.entries && groups.length ? <PrintEntries groups={groups} /> : null}
          </SheetPrintContext.Provider>
        </div>
      </div>
    </div>,
    window.document.body
  )
}
