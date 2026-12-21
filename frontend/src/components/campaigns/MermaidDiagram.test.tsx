import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import MermaidDiagram from './MermaidDiagram'
import { renderMermaid } from '../../lib/mermaid'

vi.mock('../../lib/mermaid', () => ({
  mermaidTheme: (mode: string | null) => (mode === 'light' ? 'classic' : 'classic-dark'),
  renderMermaid: vi.fn(),
}))
const mockRender = vi.mocked(renderMermaid)

const SOURCE = 'flowchart LR\n  A --> B'

const nodes = (html: string) => {
  const t = document.createElement('template')
  t.innerHTML = html
  return t.content
}
const DIAGRAM = '<svg data-testid="diagram"><text>A</text></svg>'

beforeEach(() => {
  mockRender.mockReset()
  document.documentElement.setAttribute('data-theme', 'dark')
})
afterEach(() => {
  document.documentElement.removeAttribute('data-theme')
})

describe('MermaidDiagram', () => {
  it('shows the source while rendering, then the SVG', async () => {
    let resolve: (svg: DocumentFragment) => void = () => {}
    mockRender.mockReturnValue(new Promise((r) => (resolve = r)))
    const { container } = render(<MermaidDiagram source={SOURCE} />)
    expect(container.querySelector('code')?.textContent).toBe(SOURCE)
    expect(container.querySelector('[aria-busy="true"]')).not.toBeNull()

    await act(async () => resolve(nodes(DIAGRAM)))
    expect(await screen.findByTestId('diagram')).toBeInTheDocument()
    expect(container.querySelector('code')).toBeNull()
    expect(mockRender).toHaveBeenCalledWith(
      expect.stringMatching(/^mermaid-/),
      SOURCE,
      'classic-dark'
    )
  })

  it('falls back to the source with a note and the error behind a disclosure', async () => {
    mockRender.mockRejectedValue(new Error('Parse error on line 2'))
    const { container } = render(<MermaidDiagram source={'flowchart\n  A -->'} />)
    const note = await screen.findByText('This diagram could not be rendered.')
    expect(note).toHaveAttribute('title', 'Parse error on line 2')
    expect(container.querySelector('code')?.textContent).toBe('flowchart\n  A -->')
    expect(screen.getByText('Show error').tagName).toBe('SUMMARY')
    expect(screen.getByText('Parse error on line 2')).toBeInTheDocument()
    expect(container.querySelector('[aria-busy]')).toBeNull()
  })

  it('reports a non-Error rejection too', async () => {
    mockRender.mockRejectedValue('bad diagram')
    render(<MermaidDiagram source="nonsense" />)
    expect(await screen.findByText('bad diagram')).toBeInTheDocument()
  })

  it('re-renders in the light theme when the colour mode changes', async () => {
    mockRender
      .mockResolvedValueOnce(nodes(DIAGRAM))
      .mockResolvedValueOnce(nodes('<svg data-testid="light"></svg>'))
    const { container } = render(<MermaidDiagram source={SOURCE} />)
    await screen.findByTestId('diagram')

    act(() => document.documentElement.setAttribute('data-theme', 'light'))
    await waitFor(() =>
      expect(mockRender).toHaveBeenLastCalledWith(expect.any(String), SOURCE, 'classic')
    )
    // The new drawing replaces the old one rather than joining it.
    expect(await screen.findByTestId('light')).toBeInTheDocument()
    expect(container.querySelectorAll('svg')).toHaveLength(1)
    // A fresh id per render, so the old SVG's id is never reused.
    const [first, second] = mockRender.mock.calls.map((c) => c[0])
    expect(first).not.toBe(second)
  })

  it('mounts the rendered nodes themselves, keeping its own copy', async () => {
    const drawing = nodes(DIAGRAM)
    mockRender.mockResolvedValue(drawing)
    const { container } = render(<MermaidDiagram source={SOURCE} />)
    const svg = await screen.findByTestId('diagram')
    expect(svg.namespaceURI).toBe('http://www.w3.org/2000/svg')
    expect(svg.textContent).toBe('A')
    // Copied, so the fragment still holds the drawing for a remount.
    expect(drawing.childNodes).toHaveLength(1)
    expect(container.querySelector('.wiki-mermaid')!.children).toHaveLength(1)
  })

  it('does not re-render for the same source', async () => {
    mockRender.mockResolvedValue(nodes(DIAGRAM))
    const { rerender } = render(<MermaidDiagram source={SOURCE} />)
    await screen.findByTestId('diagram')
    rerender(<MermaidDiagram source={SOURCE} />)
    expect(mockRender).toHaveBeenCalledTimes(1)
  })

  it('ignores a render that finishes after unmount', async () => {
    let reject: (e: Error) => void = () => {}
    mockRender.mockReturnValue(new Promise((_r, j) => (reject = j)))
    const errors = vi.spyOn(console, 'error').mockImplementation(() => {})
    const { unmount } = render(<MermaidDiagram source={SOURCE} />)
    await waitFor(() => expect(mockRender).toHaveBeenCalled())
    unmount()
    await act(async () => reject(new Error('late')))
    expect(errors).not.toHaveBeenCalled()
    errors.mockRestore()
  })
})
