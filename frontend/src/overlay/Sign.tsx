import type { Watching } from '../backend'
import './sign.css'

/** In sight the whole time while watch mode or perfect memory is on, with the quick way to pause it. */
export function Sign({ watching, pause }: { watching: Watching; pause: (pause: boolean) => void }) {
  const on = watching.state !== 'paused'
  const shows = watching.state === 'showing' // a task, once, which she repeats later
  return (
    <div className={on ? 'sign on' : 'sign'} data-hit role="status">
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z" />
        <circle cx="12" cy="12" r="3" />
      </svg>
      {shows ? 'Show me. Say “done” at the end' : on ? (watching.only_memory ? 'Remembering' : 'Watching') : `Paused${watching.until ? ` until ${watching.until}` : ''}`}
      <button onClick={() => pause(on)}>{shows ? 'Cancel' : on ? 'Pause 10 min' : 'Go on'}</button>
    </div>
  )
}
