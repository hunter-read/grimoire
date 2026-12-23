import { useEffect, useId, useRef, useState, type CSSProperties } from 'react'
import { useTranslation } from 'react-i18next'
import { LuBrush, LuEraser, LuHand, LuTriangleAlert } from 'react-icons/lu'
import { campaigns, type ApiError } from '../../../api'
import { ghostBtn, goldBtn } from '../wikiShared'
import type { FogTool } from './FogLayer'
import {
  DEFAULT_GRID,
  FOG_SHAPES,
  maxAcross,
  MIN_ACROSS,
  type FogGrid,
  type WikiFog,
} from './fogGeometry'

interface FogPanelProps {
  campaignId: string
  /** Null for a map that has never had any. */
  fog: WikiFog | null
  anyRevealed: boolean
  /** The picture's height over its width, null until it has loaded. */
  aspect: number | null
  error: string | null
  tool: FogTool
  onTool: (tool: FogTool) => void
  reach: number
  onReach: (reach: number) => void
  /** The grid being tried out, drawn on the map until it is applied. */
  draftGrid: FogGrid | null
  onDraftGrid: (grid: FogGrid | null) => void
  onUpdate: (changes: { enabled?: boolean } & Partial<FogGrid>) => Promise<boolean>
  onPaintAll: (kind: 'reveal' | 'hide') => void
  onDone: () => void
}

const TOOLS = [
  { id: 'reveal', Icon: LuBrush },
  { id: 'hide', Icon: LuEraser },
  { id: 'move', Icon: LuHand },
] as const

const gridOf = ({ shape, size, offset_x, offset_y }: FogGrid): FogGrid => ({
  shape,
  size,
  offset_x,
  offset_y,
})

/**
 * The GM's controls for a map page's fog (issue #138): turning it on, the brush
 * that reveals the map, and the grid it is revealed in.
 *
 * The grid is tried out on the map first and applied with a button, since
 * another grid hides everything that had been revealed.
 */
export default function FogPanel({
  campaignId,
  fog,
  anyRevealed,
  aspect,
  error,
  tool,
  onTool,
  reach,
  onReach,
  draftGrid,
  onDraftGrid,
  onUpdate,
  onPaintAll,
  onDone,
}: FogPanelProps) {
  const { t } = useTranslation()
  const ids = useId()
  const [closing, setClosing] = useState(false)
  const [closeError, setCloseError] = useState<string | null>(null)
  const on = !!fog?.enabled
  const grid = draftGrid ?? fog ?? DEFAULT_GRID
  const across = Math.round(1 / grid.size)
  // An offset beyond one cell only repeats the grid.
  const offset = (value: number) => Math.round((value / grid.size) * 100)

  const tryGrid = (changes: Partial<FogGrid>) => onDraftGrid({ ...gridOf(grid), ...changes })

  // The buttons that open and close the grid's settings go away with a press, so
  // the focus moves on to what took their place.
  const changeGrid = useRef<HTMLButtonElement>(null)
  const gridShape = useRef<HTMLSelectElement>(null)
  const choosing = on && !!draftGrid
  const wasChoosing = useRef(choosing)
  useEffect(() => {
    if (wasChoosing.current === choosing) return
    wasChoosing.current = choosing
    ;(choosing ? gridShape : changeGrid).current?.focus()
  }, [choosing])

  // The whole map is still among the campaign's resources: make that link the GMs'.
  const closeResource = async (resourceId: string) => {
    setClosing(true)
    setCloseError(null)
    try {
      await campaigns.updateResource(campaignId, resourceId, { visibility: 'gm' })
      await onUpdate({})
    } catch (e) {
      setCloseError((e as ApiError).message)
    } finally {
      setClosing(false)
    }
  }

  return (
    <section aria-labelledby={`${ids}-title`} style={panel}>
      <h3 id={`${ids}-title`} style={{ margin: 0, fontSize: 14, fontWeight: 600 }}>
        {t('wikiMap.fog.title')}
      </h3>
      <label style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 13 }}>
        <input
          type="checkbox"
          checked={on}
          onChange={(e) => void onUpdate({ enabled: e.target.checked })}
          aria-describedby={`${ids}-hint`}
        />
        {t('wikiMap.fog.enable')}
      </label>
      <p id={`${ids}-hint`} style={hint}>
        {t('wikiMap.fog.enableHint')}
      </p>

      {on && fog?.open_resource_id && (
        <div role="note" style={warning}>
          <LuTriangleAlert size={14} aria-hidden="true" style={{ flexShrink: 0 }} />
          <span style={{ flex: '1 1 200px' }}>{t('wikiMap.fog.stillOpen')}</span>
          <button
            type="button"
            disabled={closing}
            onClick={() => void closeResource(fog.open_resource_id!)}
            style={ghostBtn}
          >
            {t('wikiMap.fog.makeGmOnly')}
          </button>
        </div>
      )}

      {on && !draftGrid && (
        <>
          <div style={row}>
            <div role="group" aria-label={t('wikiMap.fog.tool')} style={row}>
              {TOOLS.map(({ id, Icon }) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={tool === id}
                  onClick={() => onTool(id)}
                  style={tool === id ? { ...ghostBtn, ...chosen } : ghostBtn}
                >
                  <Icon size={13} aria-hidden="true" /> {t(`wikiMap.fog.tools.${id}`)}
                </button>
              ))}
            </div>
            <label style={field}>
              {t('wikiMap.fog.brush')}
              <select
                value={reach}
                onChange={(e) => onReach(Number(e.target.value))}
                style={select}
              >
                <option value={0}>{t('wikiMap.fog.brushSizes.one')}</option>
                <option value={1}>{t('wikiMap.fog.brushSizes.small')}</option>
                <option value={3}>{t('wikiMap.fog.brushSizes.large')}</option>
              </select>
            </label>
          </div>
          <p style={hint}>{t('wikiMap.fog.paintHint')}</p>
          <div style={row}>
            <button
              type="button"
              disabled={aspect === null}
              onClick={() => onPaintAll('reveal')}
              style={ghostBtn}
            >
              {t('wikiMap.fog.revealAll')}
            </button>
            <button
              type="button"
              disabled={!anyRevealed || aspect === null}
              onClick={() => {
                if (window.confirm(t('wikiMap.fog.hideAllConfirm'))) onPaintAll('hide')
              }}
              style={ghostBtn}
            >
              {t('wikiMap.fog.hideAll')}
            </button>
            <button ref={changeGrid} type="button" onClick={() => tryGrid({})} style={ghostBtn}>
              {t('wikiMap.fog.changeGrid')}
            </button>
          </div>
        </>
      )}

      {on && draftGrid && (
        <fieldset style={{ border: 0, margin: 0, padding: 0, ...column }}>
          <legend style={{ fontSize: 13, fontWeight: 600, padding: 0, marginBottom: 8 }}>
            {t('wikiMap.fog.changeGrid')}
          </legend>
          <div style={row}>
            <label style={field}>
              {t('wikiMap.fog.shape')}
              <select
                ref={gridShape}
                value={grid.shape}
                onChange={(e) => tryGrid({ shape: e.target.value as FogGrid['shape'] })}
                style={select}
              >
                {FOG_SHAPES.map((shape) => (
                  <option key={shape} value={shape}>
                    {t(`wikiMap.fog.shapes.${shape}`)}
                  </option>
                ))}
              </select>
            </label>
            <label style={field}>
              {t('wikiMap.fog.across', { count: across })}
              <input
                type="range"
                min={MIN_ACROSS}
                max={maxAcross(aspect ?? 1)}
                value={across}
                onChange={(e) => tryGrid({ size: 1 / Number(e.target.value) })}
              />
            </label>
            {(['offset_x', 'offset_y'] as const).map((side) => (
              <label key={side} style={field}>
                {t(`wikiMap.fog.${side}`)}
                <input
                  type="range"
                  min={-100}
                  max={100}
                  value={offset(grid[side])}
                  onChange={(e) => tryGrid({ [side]: (Number(e.target.value) / 100) * grid.size })}
                />
              </label>
            ))}
          </div>
          {anyRevealed && <p style={hint}>{t('wikiMap.fog.gridResets')}</p>}
          <div style={row}>
            <button
              type="button"
              onClick={() => void onUpdate(draftGrid).then((ok) => ok && onDraftGrid(null))}
              style={goldBtn}
            >
              {t('wikiMap.fog.applyGrid')}
            </button>
            <button type="button" onClick={() => onDraftGrid(null)} style={ghostBtn}>
              {t('common.cancel')}
            </button>
          </div>
        </fieldset>
      )}

      {(error || closeError) && (
        <p role="alert" style={{ margin: 0, fontSize: 12, color: 'var(--danger)' }}>
          {error || closeError}
        </p>
      )}
      <div>
        <button type="button" onClick={onDone} style={goldBtn}>
          {t('common.done')}
        </button>
      </div>
    </section>
  )
}

const column: CSSProperties = { display: 'flex', flexDirection: 'column', gap: 10 }
const row: CSSProperties = { display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'flex-end' }
const panel: CSSProperties = {
  ...column,
  padding: 14,
  marginBottom: 10,
  background: 'var(--bg-card)',
  border: '1px solid var(--border)',
  borderRadius: 12,
}
const hint: CSSProperties = { margin: 0, fontSize: 12, color: 'var(--text-muted)' }
const field: CSSProperties = {
  display: 'flex',
  flexDirection: 'column',
  gap: 4,
  fontSize: 12,
  color: 'var(--text-muted)',
}
const select: CSSProperties = {
  padding: '6px 10px',
  background: 'var(--bg-deep)',
  border: '1px solid var(--border-control)',
  borderRadius: 8,
  color: 'var(--text)',
  fontSize: 13,
}
const chosen: CSSProperties = { borderColor: 'var(--gold)', color: 'var(--gold)' }
const warning: CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  flexWrap: 'wrap',
  gap: 8,
  padding: '8px 10px',
  fontSize: 13,
  border: '1px solid var(--border)',
  borderLeft: '3px solid var(--gold)',
  borderRadius: 8,
}
