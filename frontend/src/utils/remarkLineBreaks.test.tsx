import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import ReactMarkdown from 'react-markdown'
import remarkLineBreaks from './remarkLineBreaks'

const show = (text: string) =>
  render(<ReactMarkdown remarkPlugins={[remarkLineBreaks]}>{text}</ReactMarkdown>).container

describe('remarkLineBreaks', () => {
  it('keeps each line of a paragraph, after formatted text too', () => {
    const p = show('**Fireball**\nLevel: 3\nRange: 150 ft').querySelector('p')
    expect(p?.querySelectorAll('br')).toHaveLength(2)
    expect(p?.innerHTML.replace(/\n/g, '')).toBe(
      '<strong>Fireball</strong><br>Level: 3<br>Range: 150 ft'
    )
  })

  it('keeps the lines of a list item', () => {
    expect(show('- one\n  two').querySelectorAll('li br')).toHaveLength(1)
  })

  it('does not double a break the file already asked for', () => {
    expect(show('one  \ntwo').querySelectorAll('br')).toHaveLength(1)
  })

  it.each([
    ['one<br>two', 1],
    ['one<br/><BR />two', 2],
    ['one<br>\ntwo', 1],
    ['one\n\n<br><br>\n\ntwo', 2],
  ])('reads <br> as a line break: %j', (text, breaks) => {
    const container = show(text)
    expect(container.querySelectorAll('br')).toHaveLength(breaks)
    expect(container).not.toHaveTextContent(/<br/i)
  })

  it('leaves code and single lines alone', () => {
    const container = show('one line\n\n```\na\nb\n```')
    expect(container.querySelector('br')).toBeNull()
    expect(container.querySelector('code')?.textContent).toBe('a\nb\n')
  })
})
