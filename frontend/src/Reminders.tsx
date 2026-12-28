import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { describe, type Api, type Reminder, type Repeats } from './api'
import { Modal } from './Modal'
import { chime } from './voice'

export const LATER_MINUTES = 10
const AGAIN_MS = [60_000, 5 * 60_000] // the sound comes again while nobody closed it
const REPEATS: Record<Repeats, string> = {
  once: 'Once', daily: 'Every day', weekdays: 'Monday to Friday', weekly: 'Every week',
}

/** Tells each reminder that came due once, and sounds again if nobody closes it. */
export function useReminders(due: Reminder[] | undefined, tell: (text: string) => void): void {
  const told = useRef(new Set<string>())
  const latest = useRef(tell)
  useEffect(() => {
    latest.current = tell
  })
  const keys = (due ?? []).map((r) => r.key).join('\n')
  const texts = JSON.stringify((due ?? []).map((r) => [r.key, r.say]))
  useEffect(() => {
    if (!keys) return
    const fresh = (JSON.parse(texts) as [string, string][]).filter(([key]) => !told.current.has(key))
    if (fresh.length) chime()
    for (const [key, say] of fresh) {
      told.current.add(key)
      latest.current(say)
    }
    const again = AGAIN_MS.map((ms) => setTimeout(chime, ms))
    return () => again.forEach(clearTimeout)
    // The words change with the time ("yesterday"), which is no reason to sound again.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [keys])
}

/** The reminders that are due, above the message box. */
export function DueReminders(props: { due: Reminder[]; onDone: (id: number) => void; onLater: (id: number) => void }) {
  if (!props.due.length) return null
  return (
    <ul className="due" aria-label="Reminders">
      {props.due.map((r) => (
        <li key={r.id}>
          <span>{r.say}</span>
          <button onClick={() => props.onLater(r.id)}>In {LATER_MINUTES} minutes</button>
          <button className="primary" onClick={() => props.onDone(r.id)}>Done</button>
        </li>
      ))}
    </ul>
  )
}

/** What the day holds, once in the morning. */
export function MorningCard({ lines, onClose }: { lines: string[]; onClose: () => void }) {
  return (
    <section className="due" aria-label="Good morning">
      <div>
        <ul>
          {lines.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
        <button className="primary" onClick={onClose}>OK</button>
      </div>
    </section>
  )
}

/** All reminders, and a form for a new one. */
export function RemindersDialog({ api, onClose }: { api: Api; onClose: () => void }) {
  const [all, setAll] = useState<Reminder[] | null>(null)
  const [text, setText] = useState('')
  const [at, setAt] = useState('')
  const [repeats, setRepeats] = useState<Repeats>('once')
  const [problem, setProblem] = useState<string | null>(null)
  const refresh = useCallback(
    () => api.reminders().then(setAll, (error: unknown) => setProblem(describe(error))),
    [api],
  )
  useEffect(() => void refresh(), [refresh])

  const change = async (work: Promise<unknown>) => {
    setProblem(null)
    const done = await work.then(() => true, (error: unknown) => {
      setProblem(describe(error))
      return false
    })
    await refresh()
    return done
  }
  const add = async (event: FormEvent) => {
    event.preventDefault()
    if (await change(api.addReminder(text, at, repeats))) setText('')
  }

  return (
    <Modal title="Reminders" onClose={onClose}>
      <p>
        Or just say it: “Remind me at six to call Priya” or “Set a timer for ten minutes”. If the app or the laptop is
        off at that time, she tells you as soon as it is back.
      </p>
      <ul className="folders">
        {all?.map((r) => (
          <li key={r.id}>
            <span>
              {r.text}
              <small>{[r.when, r.due ? 'due now' : r.put_off && `put off until ${r.put_off}`].filter(Boolean).join(' · ')}</small>
            </span>
            {r.due && (
              <button aria-label={`Done: ${r.text}`} onClick={() => void change(api.closeReminder(r.id))}>Done</button>
            )}
            <button aria-label={`Delete: ${r.text}`} onClick={() => void change(api.deleteReminder(r.id))}>Delete</button>
          </li>
        ))}
        {all?.length === 0 && <li>None</li>}
      </ul>
      <form className="preference" onSubmit={(event) => void add(event)}>
        <label>
          Remind me of
          <input type="text" required maxLength={300} value={text} onChange={(event) => setText(event.target.value)} />
        </label>
        <label>
          When
          <input type="datetime-local" required value={at} onChange={(event) => setAt(event.target.value)} />
        </label>
        <label>
          How often
          <select value={repeats} onChange={(event) => setRepeats(event.target.value as Repeats)}>
            {(Object.keys(REPEATS) as Repeats[]).map((key) => (
              <option key={key} value={key}>{REPEATS[key]}</option>
            ))}
          </select>
        </label>
        <button type="submit">Add</button>
      </form>
      {problem && <p role="alert">{problem}</p>}
      <div className="actions">
        <button className="primary" onClick={onClose}>Close</button>
      </div>
    </Modal>
  )
}
