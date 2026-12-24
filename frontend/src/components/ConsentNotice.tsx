import type { ReactNode } from 'react'

export interface ConsentNoticeProps {
  icon: ReactNode
  title: string
  children: ReactNode
}

/** What a consent page says when there is nothing to ask, or nothing left to. */
export default function ConsentNotice({ icon, title, children }: ConsentNoticeProps) {
  return (
    <div style={{ textAlign: 'center' }}>
      {icon}
      <h1 style={{ fontSize: 20, margin: '12px 0 8px' }}>{title}</h1>
      <p style={{ fontSize: 14, color: 'var(--text-dim)', margin: 0, lineHeight: 1.6 }}>
        {children}
      </p>
    </div>
  )
}
