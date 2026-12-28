import { useEffect, useRef, useState, type CSSProperties } from 'react'
import type { Toast as Shown } from '../luna'
import './toast.css'

export const TOAST_MS = 7000

/** Says something for a few seconds. It has nothing to click, and asks for nothing. */
export function Toast({ toast }: { toast: Shown | null }) {
  const [shown, setShown] = useState<Shown | null>(null)
  const seen = useRef<number | null>(null)
  useEffect(() => {
    const id = toast?.id ?? 0
    const news = seen.current !== null && seen.current !== id // not one from before this window opened
    seen.current = id
    setShown(news ? toast : null)
    if (!news || !toast) return
    const timer = setTimeout(() => setShown(null), TOAST_MS)
    return () => clearTimeout(timer)
  }, [toast?.id]) // eslint-disable-line react-hooks/exhaustive-deps
  // "Self-improvement: asked …" gets its first part as a heading.
  const [, heading, text] = /^([^:]{1,30}): (.+)$/s.exec(shown?.text ?? '') ?? [null, '', shown?.text]
  return (
    <div className="toast-place" role="status">
      {shown && (
        <div key={shown.id} className="toast" style={{ '--stays': `${TOAST_MS}ms` } as CSSProperties}>
          {heading && <strong>{heading}</strong>}
          <p>{text}</p>
          <i aria-hidden="true" />
        </div>
      )}
    </div>
  )
}
