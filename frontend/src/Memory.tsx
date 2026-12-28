import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { describe, type Api, type Note } from './api'

const ABOUT: Record<Note['about'], string> = {
  me: 'You', people: 'People', projects: 'Projects', decisions: 'Decisions', other: 'Other',
}
const EMPTY: Note = {
  id: 0, text: '', about: 'me', kind: 'fact', always: false, until: null, by_user: true, sent_to: [], past: false,
}

const day = (date: string) => new Date(`${date}T12:00`).toLocaleDateString(undefined, { dateStyle: 'medium' })

function about(note: Note): string {
  const parts = []
  if (note.always) parts.push('told in every conversation')
  if (note.kind === 'guess') parts.push('her own guess')
  if (note.until) parts.push(note.past ? `was true until ${day(note.until)}` : `until ${day(note.until)}`)
  if (note.sent_to.length) parts.push(`sent to ${note.sent_to.join(' and ')}`)
  return parts.join(', ')
}

function Editor(props: { start: Note; onSave: (note: Note) => void; onCancel: () => void }) {
  const [note, setNote] = useState(props.start)
  const save = (event: FormEvent) => {
    event.preventDefault()
    props.onSave(note)
  }
  return (
    <form className="preference" onSubmit={save}>
      <label>
        What she should know
        <textarea
          rows={2}
          maxLength={300}
          required
          autoFocus
          value={note.text}
          onChange={(event) => setNote({ ...note, text: event.target.value })}
        />
      </label>
      <label>
        About
        <select value={note.about} onChange={(event) => setNote({ ...note, about: event.target.value as Note['about'] })}>
          {Object.entries(ABOUT).map(([key, name]) => (
            <option key={key} value={key}>{name}</option>
          ))}
        </select>
      </label>
      <label>
        How long
        <select
          value={note.kind === 'temporary' ? 'temporary' : 'fact'}
          onChange={(event) => setNote({ ...note, kind: event.target.value as Note['kind'], until: null })}
        >
          <option value="fact">Always</option>
          <option value="temporary">Until a day</option>
        </select>
      </label>
      {note.kind === 'temporary' && (
        <label>
          Last day
          <input type="date" value={note.until ?? ''} onChange={(event) => setNote({ ...note, until: event.target.value || null })} />
        </label>
      )}
      <label className="check">
        <input type="checkbox" checked={note.always} onChange={(event) => setNote({ ...note, always: event.target.checked })} />
        Tell her in every conversation, not only when it fits
      </label>
      <div className="actions">
        <button type="button" onClick={props.onCancel}>Cancel</button>
        <button type="submit" className="primary">Save</button>
      </div>
    </form>
  )
}

/** What she remembers about the user: to read, correct and delete. */
export function MemoryPage({ api }: { api: Api }) {
  const [notes, setNotes] = useState<Note[] | null>(null)
  const [settings, setSettings] = useState<{ enabled: boolean; learn: boolean } | null>(null)
  const [words, setWords] = useState('')
  const [editing, setEditing] = useState<Note | null>(null)
  const [problem, setProblem] = useState<string | null>(null)

  const refresh = useCallback(
    () =>
      Promise.all([api.notes(words), api.settings()]).then(
        ([found, current]) => {
          setNotes(found)
          setSettings(current.memory)
        },
        (error: unknown) => setProblem(describe(error)),
      ),
    [api, words],
  )
  useEffect(() => void refresh(), [refresh])

  const change = async (work: Promise<unknown>) => {
    setProblem(null)
    try {
      await work
      setEditing(null)
    } catch (error) {
      setProblem(describe(error))
    }
    await refresh()
  }
  const mode = settings && (settings.enabled ? (settings.learn ? 'on' : 'asked') : 'off')

  return (
    <>
      <p>
        Short notes about you, only from what you said yourself, never a password. The ones that fit are sent to ChatGPT
        or Claude with your message.
      </p>
      {mode && (
        <label className="setting">
          She remembers
          <select
            value={mode}
            onChange={(event) => {
              const { value } = event.target
              void change(api.changeSettings({ memory: { enabled: value !== 'off', learn: value === 'on' } }))
            }}
          >
            <option value="on">What matters, by herself</option>
            <option value="asked">Only what I ask her to</option>
            <option value="off">Nothing (off)</option>
          </select>
        </label>
      )}
      <p>
        <input
          type="search"
          aria-label="Search the notes"
          placeholder="Search"
          value={words}
          onChange={(event) => setWords(event.target.value)}
        />
      </p>
      <ul className="folders notes">
        {notes?.map((note) =>
          editing?.id === note.id ? (
            <li key={note.id}>
              <Editor start={note} onSave={(changed) => void change(api.saveNote(changed))} onCancel={() => setEditing(null)} />
            </li>
          ) : (
            <li key={note.id} className={note.past ? 'past' : undefined}>
              <span>
                {note.text}
                <small>{[ABOUT[note.about], about(note)].filter(Boolean).join(' · ')}</small>
              </span>
              <button aria-label={`Change: ${note.text}`} onClick={() => setEditing(note)}>Change</button>
              <button aria-label={`Delete: ${note.text}`} onClick={() => void change(api.deleteNote(note.id))}>Delete</button>
            </li>
          ),
        )}
        {notes?.length === 0 && <li>{words ? 'Nothing found' : 'Nothing yet. Tell her something about yourself.'}</li>}
      </ul>
      {editing?.id === 0 && (
        <Editor start={EMPTY} onSave={(note) => void change(api.saveNote(note))} onCancel={() => setEditing(null)} />
      )}
      {problem && <p role="alert">{problem}</p>}
      <div className="actions">
        {!!notes?.length && !words && (
          <button
            onClick={() => {
              if (window.confirm('Delete all notes about you? This cannot be undone.')) void change(api.deleteAllNotes())
            }}
          >
            Forget everything
          </button>
        )}
        {!editing && <button onClick={() => setEditing(EMPTY)}>Add a note</button>}
      </div>
    </>
  )
}
