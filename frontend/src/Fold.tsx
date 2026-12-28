import { useId, useState, type ReactNode } from 'react'

/** A part of a settings page that is only a line until it is opened. `lazy` parts load what they
 *  show at that moment; the others keep what was typed in them either way. */
export function Fold(props: { title: string; about?: string; lazy?: boolean; children: ReactNode }) {
  const { title, about, lazy = false, children } = props
  const [open, setOpen] = useState(false)
  const [seen, setSeen] = useState(!lazy)
  const id = useId()
  return (
    <div className="fold">
      <h3>
        <button type="button" aria-expanded={open} aria-controls={id} onClick={() => { setSeen(true); setOpen(!open) }}>
          {title}
        </button>
      </h3>
      {about && !open && <small>{about}</small>}
      <div id={id} hidden={!open}>{seen && children}</div>
    </div>
  )
}

/** A switch, with what it means in small letters below it. */
export function Check(props: {
  on: boolean
  disabled?: boolean
  onChange: (on: boolean) => void
  children: ReactNode
  hint?: ReactNode
}) {
  const id = useId()
  return (
    <div className="switch">
      <label>
        <input
          type="checkbox"
          checked={props.on}
          disabled={props.disabled}
          aria-describedby={props.hint ? id : undefined}
          onChange={(event) => props.onChange(event.target.checked)}
        />
        {props.children}
      </label>
      {props.hint && <small id={id}>{props.hint}</small>}
    </div>
  )
}
