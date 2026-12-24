import { createElement, Fragment, useContext, useEffect, useMemo } from 'react'
import type { ReactNode } from 'react'
import FieldRenderer from './FieldRenderer'
import DerivedCell from './DerivedCell'
import type { FieldDefinition } from './FieldRenderer'
import { evaluate, isVisible, computedOverrides } from './expressions'
import { entryRow, perEntryState } from './entryRows'
import type { EntryListDefinition } from './entryRows'
import OverridableValue from './OverridableValue'
import LayoutTabs from './LayoutTabs'
import TierSelect from './TierSelect'
import Pips from './Pips'
import { fieldState } from './onPick'
import SheetPortrait from './SheetPortrait'
import { actionPrompts, findAction, planAction } from './sheetActions'
import { findPrompt, PromptLauncher } from './sheetPrompts'
import type { PromptRequest } from './sheetPrompts'
import { disabledBtn, ghostBtn } from './characterStyles'
import { SheetFormulaContext } from './sheetFormulaContext'
import OrderedBlocks from './OrderedBlocks'
import PrintTabs from './print/PrintTabs'
import { usePrintMode } from './print/printMode'
import { withUniqueKeys } from './sheetOrder'
import type { OrderBlock } from './sheetOrder'
import TextMarkdown from '../TextMarkdown'

/**
 * Renders a schema's `layout_ast` — the parsed, allowlisted form of its
 * `layout_html` — as React elements.
 *
 * The security property this file exists to preserve: **nothing a schema wrote
 * is ever inserted as HTML**. The server parses `layout_html` into a plain-JSON
 * AST (backend/services/characters/layout_html.py), and this walks that AST
 * calling `createElement` with an allowlisted tag name. There is no
 * `dangerouslySetInnerHTML` anywhere in the character system, so a hostile
 * schema has no markup-injection surface to aim at — by the time a layout
 * renders, it is data, not markup.
 *
 * The allowlist is re-applied here rather than trusted from the server: the
 * same defence-in-depth rule the theme system follows for colour tokens, which
 * matters more here because a layout carries structure.
 *
 * Interactive widgets are always real components. `<g-field>` renders a
 * FieldRenderer; a schema cannot write an `<input>` of its own, so it cannot
 * forge a control that looks like part of the app.
 */

/** One node of a parsed layout: an element, or a text node. */
export interface LayoutNode {
  tag?: string
  text?: string
  attrs?: Record<string, string>
  children?: LayoutNode[]
}

type Values = Record<string, unknown>

interface ComputedDefinition {
  label?: string
  formula?: string
}

/** The parts of a schema document the layout reads. */
export interface SheetDocument {
  id?: string
  name?: string
  fields?: Record<string, FieldDefinition>
  computed?: Record<string, ComputedDefinition | string>
  content_types?: Record<string, unknown>
  styles_css?: string
  [key: string]: unknown
}

type OnChange = (name: string, value: unknown, meta?: unknown) => void

// Inside a <g-repeat>, the row being drawn: its values, its columns, and how
// to write a cell back.
interface RowScope {
  row: Values
  // The row as the sheet reads it, its `default_from` cells worked out.
  derivedRow: Values
  columns: Record<string, FieldDefinition>
  edit: (key: string, value: unknown) => void
  // A content_list's row as `row` reads it, for its per-entry fields'
  // `visible_if` and `disabled_if`. Unset for a list's row.
  entry?: Values
}

// What every node is drawn with, handed down the tree.
interface RenderContext {
  key: string
  schemaDocument?: SheetDocument
  data?: Values
  context: Values
  onChange?: OnChange
  onReset?: (name: string) => void
  onOverride?: (name: string, value: unknown) => void
  overrides: Values
  readOnly: boolean
  entries: Record<string, unknown>
  schemaId?: string
  rowScope?: RowScope
  // Opens one of the sheet's prompts, when the page showing the sheet can.
  openPrompt?: (request: PromptRequest) => void
  // Drawn for paper: every page, nothing to press, and blanks for no value.
  print?: boolean
}

interface Props {
  ast?: LayoutNode[] | null
  document?: SheetDocument
  data?: Values
  computed?: Values
  context?: Values
  onChange?: OnChange
  onReset?: (name: string) => void
  onOverride?: (name: string, value: unknown) => void
  readOnly?: boolean
  scope?: string
  entries?: Record<string, unknown>
  schemaId?: string
}

// Structural tags a layout may draw with, mirroring ALLOWED_TAGS on the server.
const ALLOWED_TAGS = new Set([
  'div',
  'span',
  'section',
  'article',
  'header',
  'footer',
  'aside',
  'main',
  'h1',
  'h2',
  'h3',
  'h4',
  'h5',
  'h6',
  'p',
  'br',
  'hr',
  'small',
  'strong',
  'em',
  'b',
  'i',
  'u',
  's',
  'ul',
  'ol',
  'li',
  'dl',
  'dt',
  'dd',
  'table',
  'thead',
  'tbody',
  'tfoot',
  'tr',
  'td',
  'th',
  'caption',
  'figure',
  'figcaption',
  'img',
  'fieldset',
  'legend',
  'label',
  // Collapsible sections. The server allowed these long before this list did,
  // so a sheet's "Other details" was flattened open - its contents drawn with
  // no box and no way to fold them away.
  'details',
  'summary',
])

const DIRECTIVES = new Set([
  'g-field',
  'g-computed',
  'g-label',
  'g-value',
  'g-repeat',
  'g-if',
  'g-section',
  'g-tabs',
  'g-tab',
  'g-option',
  'g-tier',
  'g-pips',
  'g-portrait',
  'g-action',
  'g-order',
  'g-order-item',
])

// HTML attribute → React prop, for the few that differ.
const PROP_NAMES: Record<string, string> = {
  class: 'className',
  for: 'htmlFor',
  colspan: 'colSpan',
  rowspan: 'rowSpan',
}

const VOID_TAGS = new Set(['br', 'hr', 'img'])

// Attributes a structural tag may carry, mirroring _GLOBAL_ATTRS and _TAG_ATTRS
// on the server. Anything else - `style`, an `on*` handler, a React-only prop
// such as `dangerouslySetInnerHTML` - is dropped.
const GLOBAL_ATTRS = new Set(['class', 'id', 'title', 'role'])
const TAG_ATTRS: Record<string, Set<string>> = {
  img: new Set(['src', 'alt', 'width', 'height', 'loading']),
  td: new Set(['colspan', 'rowspan']),
  th: new Set(['colspan', 'rowspan', 'scope']),
  label: new Set(['for']),
  details: new Set(['open']),
}

// Relative or https, as the server's _check_url allows.
function inertUrl(value: string): boolean {
  const candidate = value.trim().toLowerCase()
  if (!candidate || candidate.startsWith('https://') || candidate.startsWith('/')) return true
  const colon = candidate.indexOf(':')
  return colon === -1 || /[/?#]/.test(candidate.slice(0, colon))
}

function toProps(tag: string, attrs: Record<string, unknown> = {}, key: string) {
  const props: Record<string, unknown> = { key }
  const allowed = TAG_ATTRS[tag]
  for (const [name, value] of Object.entries(attrs)) {
    // Belt and braces: the server parses layouts down to string attributes
    // from a closed list, and so do we.
    if (typeof value !== 'string') continue
    if (name.startsWith('on')) continue
    if (name === 'src' && !inertUrl(value)) continue
    if (name.startsWith('data-') || name.startsWith('aria-')) {
      props[name] = value
      continue
    }
    if (!GLOBAL_ATTRS.has(name) && !allowed?.has(name)) continue
    // A boolean attribute: present means open, whatever its value. React would
    // read `open=""` as false and draw the section closed.
    if (name === 'open') {
      props.open = true
      continue
    }
    props[PROP_NAMES[name] || name] = value
  }
  return props
}

export default function LayoutRenderer({
  ast,
  document: schemaDocument,
  data,
  computed,
  // The sheet's evaluation context: field values with their `default_from`
  // defaults applied, computed values, and the resolved entries. Built from
  // raw data alone, a layout condition would never see a derived value - a
  // Spellcasting panel gated on a class-derived `is_caster` would stay hidden
  // for every wizard.
  context: sheetContext,
  onChange,
  onReset,
  // Overrules a computed value, or with `undefined` hands it back to its
  // formula. The player can override any value on the sheet.
  onOverride,
  readOnly = false,
  scope = 'gc-sheet',
  entries = {},
  schemaId,
}: Props) {
  const css = schemaDocument?.styles_css

  // A schema's stylesheet arrives already scoped to the sheet's class by the
  // server (the CSP allows inline styles, so that scoping is what confines it).
  // Removed on unmount so leaving one sheet cannot restyle the next.
  useEffect(() => {
    if (!css) return undefined
    const element = window.document.createElement('style')
    element.setAttribute('data-character-sheet', scope)
    element.textContent = css
    window.document.head.appendChild(element)
    return () => element.remove()
  }, [css, scope])

  const context = useMemo<Values>(
    () => sheetContext || { ...(data || {}), ...(computed || {}) },
    [sheetContext, data, computed]
  )
  const openPrompt = useContext(PromptLauncher) || undefined
  const print = usePrintMode()

  if (!Array.isArray(ast)) return null

  return (
    <SheetFormulaContext.Provider value={context}>
      <div className={scope}>
        {ast.map((node, index) =>
          renderNode(node, {
            key: `n${index}`,
            schemaDocument,
            data,
            context,
            onChange,
            onReset,
            onOverride,
            overrides: computedOverrides(schemaDocument, data),
            readOnly,
            entries,
            schemaId,
            openPrompt,
            print,
          })
        )}
      </div>
    </SheetFormulaContext.Provider>
  )
}

function renderChildren(children: LayoutNode[] | undefined, ctx: RenderContext): ReactNode {
  if (!Array.isArray(children)) return null
  return children.map((child, index) => renderNode(child, { ...ctx, key: `${ctx.key}-${index}` }))
}

function renderNode(node: LayoutNode, ctx: RenderContext): ReactNode {
  if (!node || typeof node !== 'object') return null

  // A text node.
  if (typeof node.text === 'string') return node.text

  const tag = node.tag
  if (!tag) return null

  if (DIRECTIVES.has(tag)) return renderDirective(node, ctx)

  if (!ALLOWED_TAGS.has(tag)) {
    // Unknown tag: render its children rather than dropping the subtree, so a
    // layout written against a newer schema version degrades to something
    // readable instead of a hole.
    return <Fragment key={ctx.key}>{renderChildren(node.children, ctx)}</Fragment>
  }

  const props = toProps(tag, node.attrs, ctx.key)
  if (ctx.print) {
    // Nothing on paper unfolds or scrolls into view.
    if (tag === 'details') props.open = true
    if (tag === 'img') props.loading = 'eager'
  }
  if (VOID_TAGS.has(tag)) return createElement(tag, props)
  return createElement(tag, props, renderChildren(node.children, ctx))
}

function renderDirective(node: LayoutNode, ctx: RenderContext): ReactNode {
  const {
    schemaDocument,
    data,
    context,
    onChange,
    onReset,
    onOverride,
    overrides = {},
    readOnly,
    key,
    entries,
    schemaId,
    print,
  } = ctx
  const attrs: Record<string, string> = node.attrs || {}
  const fields: Record<string, FieldDefinition> = schemaDocument?.fields || {}
  const name = attrs.name

  // `visible_if` hides one directive without wrapping it in a <g-if>, which
  // reads better for a single field. A broken condition shows the element
  // rather than hiding it: losing access to your own data is the worse failure.
  if (!isVisible(attrs.visible_if, context)) return null

  switch (node.tag) {
    case 'g-field': {
      // Inside a <g-repeat>, a name that matches one of the list's columns
      // addresses this row's cell rather than a field on the character.
      const rowScope = ctx.rowScope
      const scoped = rowScope?.columns?.[name]
      if (rowScope && scoped) {
        // A per-entry field draws only on the rows its `visible_if` holds for,
        // and is read-only where its `disabled_if` does.
        const entryState = rowScope.entry
          ? perEntryState(scoped, rowScope.entry, context)
          : { shown: true, locked: false }
        if (!entryState.shown) return null
        // A `readonly` column is the sheet's record, shown but not typed into.
        const columnLocked =
          readOnly || attrs.readonly !== undefined || scoped.readonly === true || entryState.locked
        return (
          <DerivedCell
            key={key}
            name={name}
            definition={{ ...scoped, ...(attrs.label ? { label: attrs.label } : {}) }}
            stored={rowScope.row?.[name]}
            worked={rowScope.derivedRow?.[name]}
            onChange={columnLocked ? undefined : (value) => rowScope.edit(name, value)}
            readOnly={columnLocked}
            hideLabel={attrs.label === ''}
            stepper={attrs.stepper}
          />
        )
      }

      const definition = fields[name]
      // A layout naming a field the schema does not declare renders nothing
      // rather than an error box: the schema validator already rejects this at
      // install, so reaching here means a stored document drifted.
      if (!definition) return null
      // A field declaring its own condition honours it wherever it is drawn, so
      // a schema does not have to repeat the condition in every layout.
      if (!isVisible(definition.visible_if, context)) return null
      const state = fieldState(name, definition, data, context)
      const editable = !readOnly && attrs.readonly === undefined
      return (
        <FieldRenderer
          key={key}
          name={name}
          definition={{ ...definition, ...(attrs.label ? { label: attrs.label } : {}) }}
          value={state.value}
          derivedValue={context?.[name]}
          derived={editable && state.derived}
          onReset={editable && state.overridden && onReset ? () => onReset(name) : undefined}
          onChange={
            readOnly ? undefined : (...args: [unknown, unknown?]) => onChange?.(name, ...args)
          }
          readOnly={readOnly || attrs.readonly !== undefined}
          hideLabel={attrs.label === ''}
          variant={attrs.variant}
          stepper={attrs.stepper}
          entries={entries}
          schemaId={schemaId || schemaDocument?.id}
          contentTypes={schemaDocument?.content_types || {}}
        />
      )
    }

    case 'g-computed': {
      const definition = computedDefinition(schemaDocument, name)
      return (
        <FieldRenderer
          key={key}
          name={name}
          definition={{
            type: 'text',
            label: attrs.label ?? definition?.label ?? name,
          }}
          value={context?.[name]}
          readOnly
          hideLabel={attrs.label === ''}
          overridden={name in overrides}
          onOverride={
            !readOnly && attrs.readonly === undefined && onOverride && definition
              ? (value) => onOverride(name, value)
              : undefined
          }
        />
      )
    }

    case 'g-label': {
      const text = attrs.text || fields[name]?.label || name || ''
      return <span key={key}>{text}</span>
    }

    case 'g-value': {
      // `formula` shows a worked-out expression instead of a named value: a
      // row's own attack bonus inside a <g-repeat>, which no computed value
      // can name. A display only; one that cannot be worked out shows a dash.
      if (attrs.formula !== undefined) {
        return <span key={key}>{formatValue(evaluate(attrs.formula, context, null), print)}</span>
      }
      const value = context?.[name]
      // `markdown` draws text as Markdown - a description kept in a list row -
      // through the same text-only renderer as the GM screen's rules. Only text
      // is drawn, and it is a display: nothing to override or edit in place.
      if (attrs.markdown !== undefined) {
        return typeof value === 'string' && value.trim() ? (
          <TextMarkdown key={key} className="gc-markdown" text={value} />
        ) : null
      }
      const editable = !readOnly && attrs.readonly === undefined
      const computedField = computedDefinition(schemaDocument, name)
      // A computed value is overridden; a plain text or number field is simply
      // edited in place. Anything else - a list, a reference - stays a display.
      if (editable && computedField && onOverride) {
        return (
          <OverridableValue
            key={key}
            label={computedField.label || name}
            display={formatValue(value)}
            raw={value}
            overridden={name in overrides}
            onOverride={(next: unknown) => onOverride(name, next)}
          />
        )
      }
      const field = fields[name]
      if (editable && field && ['text', 'number'].includes(field.type || 'text') && onChange) {
        const state = fieldState(name, field, data, context)
        return (
          <OverridableValue
            key={key}
            label={field.label || name}
            display={formatValue(value)}
            raw={value}
            overridden={state.overridden}
            onOverride={(next: unknown) => {
              // Clearing a derived field hands it back to its default; clearing
              // a plain one empties it.
              if (next === undefined && state.overridden && onReset) onReset(name)
              else onChange(name, next === undefined ? null : next)
            }}
          />
        )
      }
      return <span key={key}>{formatValue(value, print)}</span>
    }

    case 'g-if':
      return evaluate(attrs.test, context) ? (
        <Fragment key={key}>{renderChildren(node.children, ctx)}</Fragment>
      ) : null

    case 'g-tabs': {
      // Each child <g-tab> is a page; anything else inside is ignored, as a
      // stray node between pages has nowhere sensible to go.
      const tabs = (node.children || [])
        .filter((child) => child?.tag === 'g-tab')
        .filter((child) => isVisible(child.attrs?.visible_if, context))
        .map((child, index) => ({
          title:
            titleFrom(child.attrs?.title_from, context) || child.attrs?.title || String(index + 1),
          content: renderChildren(child.children, { ...ctx, key: `${key}-p${index}` }),
        }))
      if (print) return <PrintTabs key={key} tabs={tabs} />
      return <LayoutTabs key={key} tabs={tabs} scope={key} />
    }

    case 'g-tab':
      // Outside a <g-tabs> a page is just its contents.
      return <Fragment key={key}>{renderChildren(node.children, ctx)}</Fragment>

    case 'g-option': {
      // One option of a multiselect as its own checkbox, so a skill's box can
      // sit beside that skill. The field is still one list.
      const field = fields[attrs.field]
      if (!field || field.type !== 'multiselect' || attrs.value === undefined) return null
      const state = fieldState(attrs.field, field, data, context)
      const list: unknown[] = Array.isArray(state.value) ? state.value : []
      const checked = list.includes(attrs.value)
      const editable = !readOnly && onChange
      const order = optionValues(field)
      const toggle = () => {
        const next = checked ? list.filter((v) => v !== attrs.value) : [...list, attrs.value]
        // Kept in the field's own option order, as the multiselect would.
        onChange?.(
          attrs.field,
          order.filter((option) => next.includes(option))
        )
      }
      return (
        <input
          key={key}
          type="checkbox"
          // The author's class rides along, so a sheet can tell a proficiency box
          // from an expertise box in its stylesheet.
          className={['gc-option', attrs.class].filter(Boolean).join(' ')}
          title={attrs.label || attrs.value}
          // Matched to the app's other checkboxes; without it an option box
          // was the browser's default blue among gold ones.
          style={{ width: 14, height: 14, margin: 0, accentColor: 'var(--gold)' }}
          checked={checked}
          // Greyed out would print as a faint box.
          disabled={!editable && !print}
          readOnly={print}
          onChange={editable ? toggle : undefined}
          aria-label={attrs.label || attrs.value}
        />
      )
    }

    case 'g-tier': {
      const ladder = String(attrs.fields || '')
        .split(/\s+/)
        .filter((name) => fields[name]?.type === 'multiselect')
      if (!ladder.length || attrs.value === undefined) return null
      const lists = ladder.map((name): unknown[] => {
        const current = fieldState(name, fields[name], data, context).value
        return Array.isArray(current) ? current : []
      })
      // The highest rung holding the value; expertise alone still reads as
      // expertise, whatever the proficiency list says.
      let level = 0
      lists.forEach((list, index) => {
        if (list.includes(attrs.value)) level = index + 1
      })
      const labels = String(attrs.labels || '').split('|')
      const titles = String(attrs.titles || '').split('|')
      while (labels.length < ladder.length + 1) labels.push(String(labels.length))
      const editable = !readOnly && onChange
      const choose = (next: number) => {
        ladder.forEach((name, index) => {
          const order = optionValues(fields[name])
          const has = lists[index].includes(attrs.value)
          const want = index < next
          if (has === want) return
          const updated = want
            ? [...lists[index], attrs.value]
            : lists[index].filter((v) => v !== attrs.value)
          onChange?.(
            name,
            order.filter((option) => updated.includes(option))
          )
        })
      }
      return (
        <TierSelect
          key={key}
          level={level}
          labels={labels}
          titles={titles}
          label={attrs.label || attrs.value}
          disabled={!editable}
          onChange={editable ? choose : undefined}
        />
      )
    }

    case 'g-pips': {
      // `count` is a number, or a field or computed value holding one.
      const count = /^\d+$/.test(String(attrs.count || ''))
        ? Number(attrs.count)
        : Number(context?.[attrs.count]) || 0
      const usedField = fields[attrs.value]
      const used = usedField
        ? Number(fieldState(attrs.value, usedField, data, context).value) || 0
        : 0
      const editable = Boolean(!readOnly && onChange && usedField)
      return (
        <Pips
          key={key}
          count={count}
          used={used}
          label={attrs.label || attrs.value || ''}
          disabled={!editable}
          onChange={editable ? (next: number) => onChange?.(attrs.value, next) : undefined}
        />
      )
    }

    case 'g-action': {
      if (print) return null
      // A button for one of the sheet's `actions`: a rest, a level gained.
      // Pressing it works out every step against the sheet as it stands and
      // writes the result through the same path as an edit by hand, so a
      // content list's picks and losses are followed up as usual; the prompts
      // the action names open after. With `prompt` instead of `name`, the
      // button opens that prompt alone - to make a choice again.
      const action = findAction(schemaDocument, name)
      const prompt = attrs.prompt ? findPrompt(schemaDocument, attrs.prompt) : undefined
      if (!action && !prompt) return null
      const opens = action ? actionPrompts(action) : [attrs.prompt!]
      const editable = Boolean(
        !readOnly && (action ? onChange : true) && (!opens.length || ctx.openPrompt)
      )
      const run = () => {
        if (action) {
          if (action.confirm && !window.confirm(action.confirm)) return
          const patch = planAction(action, { document: schemaDocument, data, context, entries })
          // Marked `written`: the sheet's own writes set off no `on_change`.
          for (const [field, value] of Object.entries(patch)) {
            onChange?.(field, value, { written: true })
          }
        }
        for (const promptName of opens) ctx.openPrompt?.({ prompt: promptName })
      }
      return (
        <button
          key={key}
          type="button"
          className={['gc-action', attrs.class].filter(Boolean).join(' ')}
          style={editable ? ghostBtn : { ...ghostBtn, ...disabledBtn }}
          disabled={!editable}
          onClick={editable ? run : undefined}
        >
          {attrs.label || action?.label || prompt?.label}
        </button>
      )
    }

    case 'g-portrait':
      // The character's own art, not a field's: the sheet only says where.
      return <SheetPortrait key={key} className={attrs.class} />

    case 'g-section':
      return (
        <section key={key} className="gc-section" data-section={attrs.name || undefined}>
          {attrs.title ? <h3>{attrs.title}</h3> : null}
          {renderChildren(node.children, ctx)}
        </section>
      )

    case 'g-repeat': {
      // Iterates a `list` field's rows, or a `content_list`'s entries. A
      // repeat over anything else renders nothing rather than erroring.
      const rows = repeatRows(node, ctx)
      if (!rows) return null
      return (
        <Fragment key={key}>{rows.map((row) => renderChildren(node.children, row.ctx))}</Fragment>
      )
    }

    case 'g-order': {
      // Blocks the player drags into their own order, kept in a text field as
      // their keys, one per line: each row a <g-repeat> inside draws, and each
      // <g-order-item>. A block the stored order does not know yet comes first.
      const field = fields[attrs.field]
      if (!field) return <Fragment key={key}>{renderChildren(node.children, ctx)}</Fragment>
      const stored = fieldState(attrs.field, field, data, context).value
      const editable = !readOnly && Boolean(onChange)
      return (
        <OrderedBlocks
          key={key}
          className={attrs.class}
          blocks={withUniqueKeys(orderBlocks(node.children, ctx))}
          stored={stored}
          onWrite={editable ? (text) => onChange?.(attrs.field, text) : undefined}
        />
      )
    }

    case 'g-order-item':
      // Outside a <g-order> a fixed block is just its contents.
      return <Fragment key={key}>{renderChildren(node.children, ctx)}</Fragment>

    default:
      return null
  }
}

// One row of a <g-repeat>: its block key in a <g-order>, and what it is drawn with.
interface RepeatRow {
  key: string
  index: number
  count: number
  ctx: RenderContext
}

/**
 * The rows a `<g-repeat>` draws, each with the context its contents read.
 *
 * Inside a repeat, a `<g-field name="qty"/>` means *this row's* qty: the row's
 * columns shadow the character's own fields, and an edit is written back into
 * the row. Conditions read the context's copy of the rows, with their
 * `default_from` cells worked out, so a `<g-if test>` on `age` sees the number
 * the cell shows; edits go to the stored rows. The row is also `row`, which
 * `where` reads to choose the rows drawn.
 */
function repeatRows(node: LayoutNode, ctx: RenderContext): RepeatRow[] | null {
  const listName = node.attrs?.over || ''
  const rows: unknown = ctx.data?.[listName]
  if (!Array.isArray(rows)) return null
  const listDefinition = ctx.schemaDocument?.fields?.[listName] || {}
  if (listDefinition.type === 'content_list') {
    return entryRepeatRows(node, ctx, listName, listDefinition, rows)
  }
  const where = node.attrs?.where
  const derivedRows: unknown = ctx.context?.[listName]
  const columns = (listDefinition.columns || []) as FieldDefinition[]
  const columnsByKey: Record<string, FieldDefinition> = Object.fromEntries(
    columns.map((column) => [column.key, column])
  )
  const firstColumn = typeof columns[0]?.key === 'string' ? (columns[0].key as string) : ''

  const drawn: RepeatRow[] = []
  rows.forEach((row: Values | null, index: number) => {
    const derivedRow = (
      Array.isArray(derivedRows) && derivedRows[index] && typeof derivedRows[index] === 'object'
        ? derivedRows[index]
        : row || {}
    ) as Values
    // `row` first, so a column called `row` keeps reading its own cell.
    const context = { ...ctx.context, row: derivedRow, ...derivedRow, _index: index }
    // A `where` that cannot be worked out draws no row.
    if (where && !evaluate(where, context, false)) return
    const editRow = (columnKey: string, cellValue: unknown) => {
      const next = rows.map((existing: Values, i: number) =>
        i === index ? { ...existing, [columnKey]: cellValue } : existing
      )
      ctx.onChange?.(listName, next)
    }
    drawn.push({
      key: rowBlockKey(listName, row, firstColumn),
      index,
      count: rows.length,
      ctx: {
        ...ctx,
        key: `${ctx.key}-${index}`,
        context,
        rowScope: { row: row || {}, derivedRow, columns: columnsByKey, edit: editRow },
      },
    })
  })
  return drawn
}

/**
 * The rows a `<g-repeat>` over a content_list draws: one per entry, read as
 * `row` - the catalog entry with the character's per-entry values on top, its
 * id as `_ref` and the list's `row_computed` values; a freeform entry as
 * written, `_inline` included, so a sheet can leave it out. Unlike a list row,
 * the entry is not laid over the character's own names: an item's `name` would
 * hide the hero's. A `<g-field>` naming a per-entry field edits that entry's
 * value. A reference whose entry is not to hand - not installed, or not
 * fetched yet - is still drawn, with its per-entry values and id alone, as the
 * list itself keeps it.
 */
function entryRepeatRows(
  node: LayoutNode,
  ctx: RenderContext,
  listName: string,
  definition: FieldDefinition,
  rows: unknown[]
): RepeatRow[] {
  const where = node.attrs?.where
  const table = (ctx.context?._entries || ctx.entries || {}) as Record<string, unknown>
  const perFields = (definition.per_entry_fields || {}) as Record<string, FieldDefinition>
  // Drawn as the plain fields they are: a per-entry `default_from` was worked
  // out once, when the entry was added, and is not a live value.
  const columns: Record<string, FieldDefinition> = Object.fromEntries(
    Object.entries(perFields).map(([key, field]) => [
      key,
      { ...field, key, default_from: undefined },
    ])
  )
  const drawn: RepeatRow[] = []
  rows.forEach((item, index) => {
    const row = entryRow(definition as EntryListDefinition, item, ctx.context, table)
    // Something that is not a row at all has nothing to draw.
    if (!row) return
    const context = { ...ctx.context, row, _index: index }
    if (where && !evaluate(where, context, false)) return
    const stored = item as Values
    const per = (stored._per || {}) as Values
    const edit = (key: string, value: unknown) => {
      const next = rows.map((existing, i) =>
        i === index
          ? {
              ...(existing as Values),
              _per: { ...(((existing as Values)._per as Values | undefined) || {}), [key]: value },
            }
          : existing
      )
      ctx.onChange?.(listName, next)
    }
    drawn.push({
      key: rowBlockKey(listName, item, ''),
      index,
      count: rows.length,
      ctx: {
        ...ctx,
        key: `${ctx.key}-${index}`,
        context,
        rowScope: { row: per, derivedRow: per, columns, edit, entry: row },
      },
    })
  })
  return drawn
}

// A row's key in a <g-order>: a catalog reference by its id, a list row by its
// first column. Whitespace is folded, as the order keeps one key per line.
function rowBlockKey(listName: string, row: unknown, firstColumn: string): string {
  const cells = row && typeof row === 'object' ? (row as Values) : {}
  const ref = cells._ref
  if (ref !== undefined && ref !== null && ref !== '') return `${listName}:ref:${foldKey(ref)}`
  return `${listName}:${foldKey(firstColumn ? cells[firstColumn] : cells.name)}`
}

function foldKey(value: unknown): string {
  if (value === undefined || value === null || typeof value === 'object') return ''
  return String(value).replace(/\s+/g, ' ').trim()
}

/**
 * A <g-order>'s blocks in layout order: each row of a `<g-repeat>`, each
 * `<g-order-item>`, and the blocks of a `<g-if>` that holds. Anything else -
 * which the server refuses - is drawn as a block of its own, so nothing goes.
 */
function orderBlocks(children: LayoutNode[] | undefined, ctx: RenderContext): OrderBlock[] {
  const blocks: OrderBlock[] = []
  ;(children || []).forEach((child, index) => {
    const childCtx = { ...ctx, key: `${ctx.key}-${index}` }
    // A block is drawn by where it sits in the layout (and a row by its index),
    // never by its order key, which typing in a row's first column changes.
    const place = childCtx.key
    if (child?.tag === 'g-repeat') {
      for (const row of repeatRows(child, childCtx) || []) {
        blocks.push({
          key: row.key,
          id: `${place}:${row.index}`,
          identity: `${place}:${row.count}:${row.index}`,
          content: renderChildren(child.children, row.ctx),
        })
      }
    } else if (child?.tag === 'g-if') {
      if (evaluate(child.attrs?.test, ctx.context)) {
        blocks.push(...orderBlocks(child.children, childCtx))
      }
    } else if (child?.tag === 'g-order-item') {
      blocks.push({
        key: foldKey(child.attrs?.key),
        id: place,
        identity: place,
        content: renderChildren(child.children, childCtx),
      })
    } else if (child) {
      blocks.push({
        key: `#node:${index}`,
        id: place,
        identity: place,
        content: renderNode(child, childCtx),
      })
    }
  })
  return blocks
}

// The longest a tab's title may be once it comes from a field, so a long name
// can't stretch the tab bar.
const MAX_TAB_TITLE = 40

// A tab's title worked out from its `title_from` expression, or '' when there
// is none or it comes out empty - `title`, then the page number, take over.
function titleFrom(source: unknown, context: Values): string {
  if (!source) return ''
  const value = evaluate(source, context, null)
  if (value === null || value === undefined || value === false || typeof value === 'object') {
    return ''
  }
  const text = String(value).trim()
  return text.length > MAX_TAB_TITLE ? `${text.slice(0, MAX_TAB_TITLE - 1)}…` : text
}

function computedDefinition(
  schemaDocument: SheetDocument | undefined,
  name: string
): ComputedDefinition | undefined {
  const definition = schemaDocument?.computed?.[name]
  if (definition === undefined) return undefined
  // A computed value may be written as its bare formula.
  return typeof definition === 'string' ? { formula: definition } : definition
}

function optionValues(field: FieldDefinition) {
  return (field.options || []).map((option) =>
    option && typeof option === 'object' ? option.value : option
  )
}

function formatValue(value: unknown, print = false) {
  if (value === null || value === undefined || value === '' || value === false) {
    return print ? '' : '—'
  }
  if (value === true) return '✓'
  return String(value)
}
