import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import NumberStepper from './NumberStepper'
import type { NumberStepperProps } from './NumberStepper'

const renderStepper = (props: Partial<NumberStepperProps> = {}) => {
  const onChange = vi.fn()
  render(
    <NumberStepper value={5} label="HP" onChange={onChange} {...props}>
      <input aria-label="box" />
    </NumberStepper>
  )
  return onChange
}

describe('NumberStepper', () => {
  it('steps down and up by one, around the box it was given', async () => {
    const onChange = renderStepper()
    expect(screen.getByLabelText('box')).toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Decrease HP' }))
    await userEvent.click(screen.getByRole('button', { name: 'Increase HP' }))
    expect(onChange.mock.calls).toEqual([[4], [6]])
  })

  it('stops at the bounds', async () => {
    renderStepper({ value: 0, min: 0, max: 3 })
    expect(screen.getByRole('button', { name: 'Decrease HP' })).toHaveAttribute(
      'aria-disabled',
      'true'
    )
    expect(screen.getByRole('button', { name: 'Increase HP' })).toHaveAttribute(
      'aria-disabled',
      'false'
    )
  })

  it('stops at the top too', () => {
    renderStepper({ value: 3, min: 0, max: 3 })
    expect(screen.getByRole('button', { name: 'Increase HP' })).toHaveAttribute(
      'aria-disabled',
      'true'
    )
  })

  it('brings a value typed past a bound back within it', async () => {
    const onChange = renderStepper({ value: 12, max: 10 })
    await userEvent.click(screen.getByRole('button', { name: 'Decrease HP' }))
    expect(onChange).toHaveBeenCalledWith(10)
  })

  it('steps an empty field from zero', async () => {
    const onChange = renderStepper({ value: null })
    await userEvent.click(screen.getByRole('button', { name: 'Increase HP' }))
    await userEvent.click(screen.getByRole('button', { name: 'Decrease HP' }))
    expect(onChange.mock.calls).toEqual([[1], [-1]])
  })

  it('lands an empty field’s first press on its minimum, not past it', async () => {
    const onChange = renderStepper({ value: '', min: 3 })
    await userEvent.click(screen.getByRole('button', { name: 'Increase HP' }))
    expect(onChange).toHaveBeenLastCalledWith(3)
  })

  it('does nothing pressed at a bound, keeping focus there', async () => {
    const onChange = renderStepper({ value: 0, min: 0 })
    const down = screen.getByRole('button', { name: 'Decrease HP' })
    await userEvent.click(down)
    expect(onChange).not.toHaveBeenCalled()
    expect(down).toHaveFocus()
    expect(down).toBeEnabled()
  })

  it('reads a number stored as text', async () => {
    const onChange = renderStepper({ value: '8' })
    await userEvent.click(screen.getByRole('button', { name: 'Increase HP' }))
    expect(onChange).toHaveBeenCalledWith(9)
  })

  it('offers a reset only when given somewhere to reset to', async () => {
    renderStepper()
    expect(screen.queryByRole('button', { name: 'Reset HP' })).not.toBeInTheDocument()
  })

  it('resets to its target, and is idle when already there', async () => {
    const onChange = renderStepper({ value: 4, resetTo: 0 })
    await userEvent.click(screen.getByRole('button', { name: 'Reset HP' }))
    expect(onChange).toHaveBeenCalledWith(0)
  })

  it('has nothing to reset at its target', async () => {
    const onChange = renderStepper({ value: 0, resetTo: 0 })
    const reset = screen.getByRole('button', { name: 'Reset HP' })
    expect(reset).toHaveAttribute('aria-disabled', 'true')
    await userEvent.click(reset)
    expect(onChange).not.toHaveBeenCalled()
  })

  it('does nothing without a way to change the value', () => {
    render(
      <NumberStepper value={1} label="HP" resetTo={0}>
        <span />
      </NumberStepper>
    )
    for (const button of screen.getAllByRole('button')) {
      expect(button).toHaveAttribute('aria-disabled', 'true')
    }
  })
})
