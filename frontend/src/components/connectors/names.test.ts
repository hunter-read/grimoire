import { describe, expect, it } from 'vitest'
import { helpUrlFor, hostOf, serverName } from './names'

describe('names', () => {
  it('takes the host of an address', () => {
    expect(hostOf('https://vtt.example.com:8443/x')).toBe('vtt.example.com:8443')
    expect(hostOf('not a url')).toBe('not a url')
  })

  it('names a server by its name, else its host', () => {
    expect(serverName({ label: 'Friday', address: 'https://a.example' })).toBe('Friday')
    expect(serverName({ label: '', address: 'https://a.example' })).toBe('a.example')
  })

  it('joins a key page onto an address once it looks like one', () => {
    expect(helpUrlFor('https://a.example/', '/profile')).toBe('https://a.example/profile')
    expect(helpUrlFor(' https://a.example ', '/profile')).toBe('https://a.example/profile')
    expect(helpUrlFor('a.example', '/profile')).toBe('')
    expect(helpUrlFor('https://a.example', '')).toBe('')
  })
})
