import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { describe, type Api, type Learned, type WatchSettings, type Watched } from './api'
import { Check, Fold } from './Fold'

function useLoaded<T>(load: () => Promise<T>) {
  const [found, setFound] = useState<T | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const refresh = useCallback(() => load().then(setFound, (error: unknown) => setProblem(describe(error))), [load])
  useEffect(() => void refresh(), [refresh])
  const change = async (work: Promise<unknown>) => {
    setProblem(null)
    try {
      await work
    } catch (error) {
      setProblem(describe(error))
    }
    await refresh()
  }
  return { found, problem, change }
}

/** Programs or websites that are never kept. */
function Excluded(props: { title: string; example: string; names: string[]; save: (names: string[]) => void }) {
  const { title, example, names, save } = props
  const [name, setName] = useState('')
  const add = (event: FormEvent) => {
    event.preventDefault()
    if (name.trim()) save([...names, name.trim()])
    setName('')
  }
  return (
    <>
      <h3>{title}</h3>
      {names.length > 0 && (
        <ul className="folders">
          {names.map((one) => (
            <li key={one}>
              <span>{one}</span>
              <button aria-label={`Remove ${one}`} onClick={() => save(names.filter((n) => n !== one))}>Remove</button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={add}>
        <input type="text" aria-label={title} placeholder={example} value={name} onChange={(event) => setName(event.target.value)} />
        <button type="submit" disabled={!name.trim()}>Add</button>
      </form>
    </>
  )
}

/** The switch for watch mode, what it keeps, and what she has seen. */
export function WatchPage({ api }: { api: Api }) {
  const load = useCallback(() => api.watched(), [api])
  const { found, problem, change } = useLoaded<Watched>(load)
  const save = (watch: Partial<WatchSettings>) => void change(api.changeSettings({ watch }))
  if (!found) return problem ? <p role="alert">{problem}</p> : <p>Loading…</p>
  const forget = (hours?: number) => {
    if (hours === undefined && !window.confirm('Delete everything she has seen, also in perfect memory? This cannot be undone.')) return
    void change(api.forgetWatched(hours))
  }
  return (
    <>
      <Check
        on={found.enabled}
        onChange={(enabled) => save({ enabled })}
        hint="She notices which program, window and page you use and which buttons you click. While it is on, the last 10 minutes of that go to ChatGPT or Claude with each message. A sign on the screen shows it the whole time. You can also say “watch me” and “stop watching”."
      >
        Watch mode
      </Check>
      <Check
        on={found.review}
        onChange={(review) => save({ review })}
        hint="When the laptop is plugged in and you are away, up to 12 shortened examples of what went wrong go to Claude, and with watch mode on also how often you used which programs and sites. Uses a little of your Claude plan, and works without watch mode too."
      >
        Learn once a day
      </Check>
      <Fold title="Exactly what is kept and sent">
        <ul>
          <li>What she sees is kept only on this laptop, and deleted after {found.keep_days} days. No pictures of the screen.</li>
          <li>
            With each message go at most 12 lines: programs, window titles, sites, page titles and names of buttons. If you
            ask about earlier, she looks up more, and that is sent too.
          </li>
          <li>
            Never kept: what you type, passwords, password managers, private windows, and pages for signing in, banking and
            paying, as far as they can be recognised. Of messengers, mail and notes only the program or the site. Clicks in
            the browser and in games are not noticed. She cannot know every bank, so exclude yours below.
          </li>
          <li>
            The examples for learning are what you said and how you corrected her, without addresses, numbers and paths. Of
            programs and sites only how often, without titles.
          </li>
        </ul>
      </Fold>
      <Fold title="What she never watches, and for how long she keeps the rest">
        <label className="setting">
          Delete what she has seen after
          <select value={found.keep_days} onChange={(event) => save({ keep_days: Number(event.target.value) })}>
            {[...new Set([1, 3, 7, 14, 30, found.keep_days])].sort((a, b) => a - b).map((days) => (
              <option key={days} value={days}>{days === 1 ? '1 day' : `${days} days`}</option>
            ))}
          </select>
        </label>
        <Excluded title="Programs she never watches" example="Spotify" names={found.excluded_apps} save={(excluded_apps) => save({ excluded_apps })} />
        <Excluded title="Websites she never watches" example="example.com" names={found.excluded_sites} save={(excluded_sites) => save({ excluded_sites })} />
      </Fold>
      {problem && <p role="alert">{problem}</p>}
      <h3>What she has seen</h3>
      <div className="row">
        {found.state === 'on' && <button onClick={() => void change(api.pauseWatching(10))}>Pause for 10 minutes</button>}
        {found.state === 'paused' && <button onClick={() => void change(api.pauseWatching(0))}>Go on (paused until {found.sign?.until})</button>}
        {found.seen.length > 0 && <button onClick={() => forget(1)}>Forget the last hour</button>}
        {found.seen.length > 0 && <button onClick={() => forget()}>Forget everything</button>}
      </div>
      <ul className="log">
        {found.seen.map((entry) => (
          <li key={entry.id}>
            <time>{new Date(entry.at).toLocaleString()}</time>
            <span>{entry.text}</span>
          </li>
        ))}
        {found.seen.length === 0 && <li>Nothing yet</li>}
      </ul>
    </>
  )
}

interface Entry { key: string; id: number; kind: 'lessons' | 'learned'; heading: string; text: string; prompt?: string }

function EntryRow(props: { entry: Entry; save: (text: string, prompt?: string) => void; remove: () => void }) {
  const { entry, save, remove } = props
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(entry.text)
  const [prompt, setPrompt] = useState(entry.prompt)
  if (editing) {
    return (
      <li>
        <form className="preference" onSubmit={(event) => { event.preventDefault(); setEditing(false); save(text, prompt) }}>
          <label>
            {entry.kind === 'lessons' ? 'What you meant' : 'What she learned'}
            <textarea rows={2} minLength={3} maxLength={160} required autoFocus value={text} onChange={(event) => setText(event.target.value)} />
          </label>
          {prompt !== undefined && (
            <label>
              Prompt for Claude Code
              <textarea rows={5} maxLength={1500} value={prompt} onChange={(event) => setPrompt(event.target.value)} />
            </label>
          )}
          <div className="actions">
            <button type="button" onClick={() => setEditing(false)}>Cancel</button>
            <button type="submit" className="primary">Save</button>
          </div>
        </form>
      </li>
    )
  }
  return (
    <li>
      <span>
        {entry.heading && <>“{entry.heading}”</>}
        {entry.heading ? <small>meant: {entry.text}</small> : entry.text}
        {entry.prompt && <small>{entry.prompt}</small>}
      </span>
      <button aria-label={`Change: ${entry.heading || entry.text}`} onClick={() => { setText(entry.text); setPrompt(entry.prompt); setEditing(true) }}>Change</button>
      <button aria-label={`Delete: ${entry.heading || entry.text}`} onClick={remove}>Delete</button>
    </li>
  )
}

/** Everything she learned, to read, correct and delete, and how well she did each week. */
export function LearnedPage({ api }: { api: Api }) {
  const load = useCallback(() => api.learned(), [api])
  const { found, problem, change } = useLoaded<Learned>(load)
  if (!found) return problem ? <p role="alert">{problem}</p> : <p>Loading…</p>
  const of = (kind: 'habit' | 'missing', state?: string): Entry[] =>
    found.learned
      .filter((one) => one.kind === kind && (!state || one.state === state))
      .map((one) => ({ key: `l${one.id}`, id: one.id, kind: 'learned', heading: '', text: one.text, prompt: kind === 'missing' ? one.prompt : undefined }))
  const list = (title: string, about: string, entries: Entry[]) =>
    entries.length > 0 && (
      <>
        <h3>{title}</h3>
        <p>{about}</p>
        <ul className="folders notes">
          {entries.map((entry) => (
            <EntryRow
              key={entry.key}
              entry={entry}
              save={(text, prompt) => void change(api.changeLearned(entry.kind, entry.id, text, prompt))}
              remove={() => void change(entry.kind === 'lessons' ? api.deleteLesson(entry.id) : api.deleteLearned(entry.id))}
            />
          ))}
        </ul>
      </>
    )
  const nothing = found.lessons.length + found.learned.length + found.tasks.length === 0
  return (
    <>
      <h3>How well she understood you</h3>
      <table className="scores">
        <thead>
          <tr><th>Week from</th><th>Understood first time</th><th>Had to repeat</th><th>Corrected</th><th>Failed steps</th></tr>
        </thead>
        <tbody>
          {found.scores.map((week) => (
            <tr key={week.begins}>
              <td>{new Date(`${week.begins}T12:00`).toLocaleDateString(undefined, { dateStyle: 'medium' })}</td>
              <td>{week.first_time === null ? '–' : `${week.first_time}% of ${week.messages}`}</td>
              <td>{week.repeated + week.asked_again}</td>
              <td>{week.corrected}</td>
              <td>{week.failed}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        Counted on this laptop by fixed rules, so it is an estimate: a mistake that you did not mention is not counted.
        {found.reviewed_at ? ` Last daily review: ${new Date(found.reviewed_at).toLocaleString()}.` : ' No daily review yet.'}
      </p>
      {problem && <p role="alert">{problem}</p>}
      {list('What you meant', 'She uses these to understand you better. Correct or delete one if it is wrong.',
        found.lessons.map((one) => ({ key: `m${one.id}`, id: one.id, kind: 'lessons', heading: one.said, text: one.meant })))}
      {list('How you work', 'Told to her with each conversation, so that she knows what you mean.', of('habit'))}
      {found.tasks.length > 0 && (
        <>
          <h3>Tasks you showed her</h3>
          <p>Say the name, and she does it again. To change one, show it to her again and use the same name.</p>
          <ul className="folders notes">
            {found.tasks.map((task) => (
              <li key={task.id}>
                <span>
                  {task.name}
                  <small style={{ whiteSpace: 'pre-line' }}>{task.text}</small>
                </span>
                <button aria-label={`Delete: ${task.name}`} onClick={() => void change(api.deleteShown(task.id))}>Delete</button>
              </li>
            ))}
          </ul>
        </>
      )}
      {list('What she cannot do yet', 'She prepared a prompt for Claude Code. It goes out by itself only in Self-improvement mode, and never if it is about her own rules. Otherwise ask her to send it.', of('missing', 'waiting'))}
      {list('Sent to Claude Code', 'She asked for these by herself.', of('missing', 'sent'))}
      {nothing && <p>Nothing yet. She learns when you correct her, repeat yourself or stop her.</p>}
      {found.lessons.length + found.learned.length > 0 && (
        <div className="actions">
          <button
            onClick={() => {
              if (window.confirm('Delete everything she has learned? This cannot be undone.')) void change(api.deleteLearned())
            }}
          >
            Delete all lessons and habits
          </button>
        </div>
      )}
    </>
  )
}
