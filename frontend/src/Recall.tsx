import { useCallback, useEffect, useState } from 'react'
import { describe, type Api, type OpenedEntry, type Recalled, type RecallSettings } from './api'
import { Check, Fold } from './Fold'

const time = (at: string) => new Date(at).toLocaleTimeString(undefined, { timeStyle: 'short' })

function about({ kind, app, title, site }: OpenedEntry): string {
  const name = title && `“${title}”`
  return kind === 'page' ? [name, site].filter(Boolean).join(' on ') : [name, app].filter(Boolean).join(' in ')
}

function when({ first, last, seconds }: OpenedEntry): string {
  const begin = new Date(first).toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' })
  const long = seconds >= 60 ? `, ${Math.round(seconds / 60)} min` : ''
  return `${begin}${time(first) === time(last) ? '' : ` to ${time(last)}`}${long}`
}

/** The switch for perfect memory, what it keeps, and a search in it. */
export function RecallPage({ api }: { api: Api }) {
  const [found, setFound] = useState<Recalled | null>(null)
  const [words, setWords] = useState('')
  const [problem, setProblem] = useState<string | null>(null)
  const [changes, setChanges] = useState(0)
  useEffect(() => {
    let current = true // an older search must not replace the result of a newer one
    api.opened(words).then(
      (result) => current && setFound(result),
      (error: unknown) => current && setProblem(describe(error)),
    )
    return () => void (current = false)
  }, [api, words, changes])
  const change = useCallback(async (work: Promise<unknown>) => {
    setProblem(null)
    try {
      await work
    } catch (error) {
      setProblem(describe(error))
    }
    setChanges((count) => count + 1)
  }, [])
  const save = (recall: Partial<RecallSettings>) => void change(api.changeSettings({ recall }))
  if (!found) return problem ? <p role="alert">{problem}</p> : <p>Loading…</p>
  const { sign } = found
  return (
    <>
      <Check
        on={found.enabled}
        onChange={(enabled) => save({ enabled })}
        hint="Finds again what you had open, such as “that website about microphones yesterday”. It stays on this laptop, and only what such a search finds is sent. A sign on the screen shows it the whole time. You can also say “turn on perfect memory”."
      >
        Perfect memory
      </Check>
      <Fold title="Exactly what is kept and sent">
      <ul>
        <li>
          Kept only on this laptop: when a program, window or page was in front and for how long, its title, and for pages
          the site and the address. Deleted after {found.keep_days === 1 ? '1 day' : `${found.keep_days} days`}. No
          pictures, and nothing of what you click.
        </li>
        <li>
          Nothing goes out with your messages. Only when you ask her about something you had open, what that search finds
          (at most 8 lines with time, title, site and program) goes to ChatGPT or Claude. Mail addresses and long numbers
          are taken out of the titles first.
        </li>
        <li>
          Never kept: what you type, passwords, password managers, private windows, and pages for signing in, banking and
          paying, as far as they can be recognised. Of messengers, mail and notes only the program or the site.
        </li>
        <li>
          Addresses are shortened, because they can contain keys: what comes after “?” is left out, except what you
          searched for and which video it was. If the rest looks private too, only the start page of the site is kept.
        </li>
        <li>
          Programs and websites that you exclude under “Watch mode” are not kept here either. What was kept before that
          stays until you delete it below.
        </li>
      </ul>
      </Fold>
      <label className="setting">
        Delete it after
        <select value={found.keep_days} onChange={(event) => save({ keep_days: Number(event.target.value) })}>
          {[...new Set([1, 3, 7, 14, 30, found.keep_days])].sort((a, b) => a - b).map((days) => (
            <option key={days} value={days}>{days === 1 ? '1 day' : `${days} days`}</option>
          ))}
        </select>
      </label>
      <h3>What you had open</h3>
      <input
        type="search"
        aria-label="Search what you had open"
        placeholder="Search"
        maxLength={200}
        value={words}
        onChange={(event) => setWords(event.target.value)}
      />
      <div className="row">
        {found.enabled && sign?.state === 'on' && (
          <button onClick={() => void change(api.pauseWatching(10))}>Pause for 10 minutes</button>
        )}
        {found.enabled && sign?.state === 'paused' && (
          <button onClick={() => void change(api.pauseWatching(0))}>Go on (paused until {sign.until})</button>
        )}
        <button onClick={() => void change(api.forgetWatched(1))}>Forget the last hour</button>
        <button
          onClick={() => {
            if (window.confirm('Delete everything that was seen, also by watch mode? This cannot be undone.')) {
              void change(api.forgetWatched())
            }
          }}
        >
          Forget everything
        </button>
      </div>
      <p>Pausing and forgetting count for watch mode too.</p>
      {problem && <p role="alert">{problem}</p>}
      <ul className="folders notes">
        {found.opened.map((entry) => (
          <li key={entry.id}>
            <span>
              {about(entry)}
              <small>{when(entry)}</small>
              {entry.address && <small>{entry.address}{entry.whole ? '' : ' (shortened)'}</small>}
            </span>
            <button aria-label={`Delete: ${about(entry)}`} onClick={() => void change(api.deleteOpened(entry.id))}>Delete</button>
          </li>
        ))}
        {found.opened.length === 0 && <li>{words.trim() ? 'Nothing found' : 'Nothing yet'}</li>}
      </ul>
    </>
  )
}
