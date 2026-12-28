import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import ReactMarkdown from 'react-markdown'
import remarkLooseBold from './remarkLooseBold'

const show = (text: string) =>
  render(<ReactMarkdown remarkPlugins={[remarkLooseBold]}>{text}</ReactMarkdown>).container

describe('remarkLooseBold', () => {
  it.each([
    ['**editing **\nFiona', '<p><strong>editing</strong>\nFiona</p>'],
    ['- **Name: **text', '<strong>Name:</strong> text'],
    ['**Note:**text **Warning: **text', '**Note:**text <strong>Warning:</strong> text'],
    ['a **b ** c **d ** e', '<p>a <strong>b</strong> c <strong>d</strong> e</p>'],
  ])('reads %j as bold', (text, html) => {
    expect(show(text).innerHTML).toContain(html)
  })

  it.each(['2 ** 3 ** 4', 'a**b + c **d', '`**code **`', '**open only', '*** three ***x'])(
    'leaves %j as it is',
    (text) => {
      expect(show(text).querySelector('strong')).toBeNull()
    }
  )
})
