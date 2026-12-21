import { beforeEach, describe, expect, it, vi } from 'vitest'

const mermaid = vi.hoisted(() => ({
  initialize: vi.fn(),
  render: vi.fn(),
}))
vi.mock('mermaid', () => ({ default: mermaid }))

import { mermaidTheme, renderMermaid } from './mermaid'

beforeEach(() => {
  vi.clearAllMocks()
  mermaid.render.mockResolvedValue({ svg: '<svg><text>A</text></svg>', diagramType: 'flowchart' })
})

describe('mermaidTheme', () => {
  it('maps light to the classic theme and everything else to classic dark', () => {
    expect(mermaidTheme('light')).toBe('classic')
    expect(mermaidTheme('dark')).toBe('classic-dark')
    expect(mermaidTheme(null)).toBe('classic-dark')
  })
})

describe('renderMermaid', () => {
  it('renders under the strict security level, without images, in the given theme', async () => {
    const out = await renderMermaid('m1', 'flowchart LR\n A-->B', 'classic')
    expect(out.querySelector('svg > text')?.textContent).toBe('A')
    expect(mermaid.initialize).toHaveBeenCalledWith(
      expect.objectContaining({
        startOnLoad: false,
        securityLevel: 'strict',
        imageLabels: false,
        theme: 'classic',
      })
    )
    // A diagram's own config can't undo that, nor Mermaid's defaults, nor
    // change the theme.
    const { secure } = mermaid.initialize.mock.calls[0][0] as { secure: string[] }
    expect(secure).toEqual(
      expect.arrayContaining(['secure', 'securityLevel', 'maxTextSize', 'theme', 'themeVariables'])
    )
    expect(mermaid.render).toHaveBeenCalledWith('m1', 'flowchart LR\n A-->B')
  })

  it("passes on Mermaid's error for a bad diagram", async () => {
    mermaid.render.mockRejectedValue(new Error('Syntax error'))
    await expect(renderMermaid('m2', 'nonsense', 'classic-dark')).rejects.toThrow('Syntax error')
  })

  it('passes the output through tidyDiagram', async () => {
    mermaid.render.mockResolvedValue({
      svg: '<svg><a href="javascript:alert(1)" onclick="alert(2)"><text>x</text></a></svg>',
      diagramType: 'flowchart',
    })
    const a = (await renderMermaid('m3', 'flowchart LR\n A-->B', 'classic-dark')).querySelector(
      'a'
    )!
    expect(a.getAttributeNames()).toEqual([])
  })
})
