/**
 * This page load's name for itself, sent with every request as `X-Client-Id`.
 *
 * A live event carries it back as `origin`, so the tab that made a change can
 * tell its own from somebody else's. Random and new on every load: it says
 * nothing about who is using it.
 */
function randomId(): string {
  // `crypto.randomUUID` needs HTTPS, which a home server often goes without.
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
}

export const CLIENT_ID = randomId()
