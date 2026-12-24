import type { ReactNode } from 'react'

export interface ConsentPageProps {
  width?: number
  children: ReactNode
}

/** A page of its own, without the app shell, that asks before letting an app in. */
export default function ConsentPage({ width = 460, children }: ConsentPageProps) {
  return (
    <div
      style={{
        minHeight: '100vh',
        background: 'var(--bg-deep)',
        color: 'var(--text)',
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '32px 16px',
        boxSizing: 'border-box',
      }}
    >
      <main
        style={{
          width,
          maxWidth: '100%',
          background: 'var(--bg-panel)',
          border: '1px solid var(--border)',
          borderRadius: 12,
          padding: 24,
          boxSizing: 'border-box',
        }}
      >
        {children}
      </main>
    </div>
  )
}
