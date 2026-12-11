import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import LayoutRenderer from './LayoutRenderer'
import type { LayoutNode } from './LayoutRenderer'

vi.mock('../../api', () => ({
  characters: {
    portraitUrl: (id: string, v: number) => `/api/characters/${id}/portrait?v=${v}`,
    imageUrl: (id: string, field: string, v: number) =>
      `/api/characters/${id}/images/${field}?v=${v}`,
  },
}))

// `<g-field stepper>` (issue #1081): the field's own −/+, so a sheet need not
// spend two or three actions on each number it wants to step.
const DOC = {
  fields: {
    strength_temp: { type: 'number', label: 'STR change', default: 0 },
    equipment: {
      type: 'list',
      columns: [
        { key: 'name', type: 'text', label: 'Name' },
        { key: 'qty', type: 'number', label: 'Qty', min: 0 },
      ],
    },
  },
  computed: {},
}

const renderLayout = (ast: LayoutNode[], onChange = vi.fn()) => {
  render(
    <LayoutRenderer
      ast={ast}
      document={DOC}
      data={{ strength_temp: 2, equipment: [{ name: 'Torch', qty: 0 }] }}
      computed={{}}
      onChange={onChange}
    />
  )
  return onChange
}

describe('LayoutRenderer — steppers', () => {
  it('steps a field on the character and resets it', async () => {
    const onChange = renderLayout([
      { tag: 'g-field', attrs: { name: 'strength_temp', stepper: 'reset' }, children: [] },
    ])
    await userEvent.click(screen.getByRole('button', { name: 'Increase STR change' }))
    expect(onChange).toHaveBeenLastCalledWith('strength_temp', 3)
    await userEvent.click(screen.getByRole('button', { name: 'Reset STR change' }))
    expect(onChange).toHaveBeenLastCalledWith('strength_temp', 0)
  })

  it('steps a row’s cell inside a repeat, held to its minimum', async () => {
    const onChange = renderLayout([
      {
        tag: 'g-repeat',
        attrs: { over: 'equipment' },
        children: [{ tag: 'g-field', attrs: { name: 'qty', stepper: '' }, children: [] }],
      },
    ])
    expect(screen.getByRole('button', { name: 'Decrease Qty' })).toHaveAttribute(
      'aria-disabled',
      'true'
    )
    await userEvent.click(screen.getByRole('button', { name: 'Increase Qty' }))
    expect(onChange).toHaveBeenCalledWith('equipment', [{ name: 'Torch', qty: 1 }])
  })

  it('draws no stepper without the attribute', () => {
    renderLayout([{ tag: 'g-field', attrs: { name: 'strength_temp' }, children: [] }])
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })

  it('draws no buttons on a read-only sheet', () => {
    render(
      <LayoutRenderer
        ast={[{ tag: 'g-field', attrs: { name: 'strength_temp', stepper: 'reset' }, children: [] }]}
        document={DOC}
        data={{ strength_temp: 2 }}
        computed={{}}
        readOnly
      />
    )
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
  })
})
