import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { describe, type Api, type Night } from './api'

const LOOK_AGAIN = 10_000 // milliseconds, while she works
const STATES = { waiting: 'Waiting', working: 'At work', done: 'Done', 'needs you': 'Needs you', failed: 'Failed' }

/** The list that Claude Code works through while the user sleeps, and what came of it. */
export function NightPage({ api }: { api: Api }) {
  const [night, setNight] = useState<Night | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [text, setText] = useState('')
  const [project, setProject] = useState('')
  const [busy, setBusy] = useState(false)
  const refresh = useCallback(() => api.night().then(setNight, (error: unknown) => setProblem(describe(error))), [api])
  useEffect(() => {
    void refresh()
    const timer = window.setInterval(() => void refresh(), LOOK_AGAIN)
    return () => window.clearInterval(timer)
  }, [refresh])
  const change = async (work: Promise<unknown>) => {
    setProblem(null)
    setBusy(true)
    try {
      await work
      return true
    } catch (error) {
      setProblem(describe(error))
      return false
    } finally {
      setBusy(false)
      await refresh()
    }
  }
  if (!night) return problem ? <p role="alert">{problem}</p> : <p>Loading…</p>

  const chosen = project || night.projects[0] || ''
  const open = night.items.filter((item) => item.state === 'waiting' || item.state === 'working')
  const ended = night.items.filter((item) => !open.includes(item)).reverse()
  const add = (event: FormEvent) => {
    event.preventDefault()
    void change(api.addNightItem(text.trim(), chosen)).then((added) => added && setText(''))
  }
  const row = (item: Night['items'][number]) => (
    <li key={item.id}>
      <span>
        {item.text}
        <small>
          {STATES[item.state]} · {item.project}
          {item.note && `. ${item.note}`} {item.tests}
        </small>
        {item.asks && <small><strong>For you: </strong>{item.asks}</small>}
      </span>
      {item.state !== 'working' && (
        <button aria-label={`Remove: ${item.text}`} disabled={busy} onClick={() => void change(api.removeNightItem(item.id))}>Remove</button>
      )}
    </li>
  )
  return (
    <>
      <p>
        Give her a list before you go to bed. Claude Code works through it in a copy of the project, tests each item, and
        waits when your Claude plan is used up. Your own files do not change until you take the work over.
      </p>
      <h3>The list</h3>
      {open.length > 0 ? <ul className="folders notes">{open.map(row)}</ul> : <p>Nothing on the list.</p>}
      <form onSubmit={add}>
        <textarea
          aria-label="New item"
          rows={3}
          maxLength={2000}
          placeholder="One complete task. Nobody can ask you about it at night."
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
        <select aria-label="Project" value={chosen} onChange={(event) => setProject(event.target.value)}>
          {night.projects.map((name) => <option key={name}>{name}</option>)}
        </select>
        <button type="submit" disabled={busy || text.trim().length < 5}>Add</button>
      </form>
      <div className="actions">
        {night.running ? (
          <button disabled={busy} onClick={() => void change(api.stopNight())}>Stop the night shift</button>
        ) : (
          <button className="primary" disabled={busy || open.length === 0} onClick={() => void change(api.startNight())}>
            Start the night shift
          </button>
        )}
      </div>
      {problem && <p role="alert">{problem}</p>}
      <p role="status">
        {night.running ? night.waits || 'At work.' : night.ended && `Last time: ${night.ended}`}
      </p>
      {night.offers.map((offer) => (
        <section key={offer.project}>
          <h3>Ready for {offer.project}</h3>
          <ul>{offer.titles.map((title, index) => <li key={index}>{title}</li>)}</ul>
          {offer.careful.length > 0 && (
            <p>
              <strong>Look at these files first, </strong>
              because they are about safety, permissions or secrets: {offer.careful.join(', ')}
            </p>
          )}
          <button disabled={busy || night.running} onClick={() => void change(api.takeOverNight(offer))}>
            Take the work over
          </button>
        </section>
      ))}
      {ended.length > 0 && (
        <>
          <h3>Finished</h3>
          <ul className="folders notes">{ended.map(row)}</ul>
        </>
      )}
      <h3>Good to know</h3>
      <ul>
        <li>The laptop has to be plugged in, with the lid open and this app running. The screen may go dark.</li>
        <li>She sends the project’s code to Claude, and uses your Claude plan. She stops when it would cost extra.</li>
        <li>She asks nothing at night. What needs your permission is left out and listed here in the morning.</li>
        <li>Only a fixed list of commands may run, without pushing or deleting. The tests do run code that Claude wrote.</li>
      </ul>
    </>
  )
}
