import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { describe, type Api, type Story } from './api'
import { Modal } from './Modal'

const FIELDS: ['characters' | 'setting' | 'style' | 'notes', string, string, number][] = [
  ['characters', 'Characters', 'Who is in it, and who you are', 5],
  ['setting', 'Setting', 'Where and when it happens, and how it begins', 4],
  ['style', 'How it is told', 'Such as: slow and eerie, in the past tense, long scenes', 2],
  ['notes', 'What has happened', 'She keeps this up to date herself. You can correct it.', 5],
]
const EMPTY: Story = { id: '', name: '', characters: '', setting: '', style: '', notes: '', conversations: [] }

function Editor(props: { start: Story; onSave: (story: Story) => void; onCancel: () => void }) {
  const [story, setStory] = useState(props.start)
  const save = (event: FormEvent) => {
    event.preventDefault()
    props.onSave(story)
  }
  return (
    <form className="preference" onSubmit={save}>
      <label>
        Name
        <input
          type="text"
          required
          maxLength={80}
          autoFocus
          value={story.name}
          onChange={(event) => setStory({ ...story, name: event.target.value })}
        />
      </label>
      {FIELDS.map(([key, title, hint, rows]) => (
        <label key={key}>
          {title}
          <textarea
            rows={rows}
            maxLength={6000}
            placeholder={hint}
            value={story[key]}
            onChange={(event) => setStory({ ...story, [key]: event.target.value })}
          />
        </label>
      ))}
      <div className="actions">
        <button type="button" onClick={props.onCancel}>Cancel</button>
        <button type="submit" className="primary">Save</button>
      </div>
    </form>
  )
}

export function StoriesDialog(props: {
  api: Api
  /** Goes on where the story stopped, or begins it. */
  onPlay: (story: Story, fresh: boolean) => void
  onDeleted: (story: Story) => void
  onClose: () => void
}) {
  const { api } = props
  const [stories, setStories] = useState<Story[] | null>(null)
  const [editing, setEditing] = useState<Story | null>(null)
  const [told, setTold] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)

  const refresh = useCallback(
    () => api.stories().then(setStories, (error: unknown) => setProblem(describe(error))),
    [api],
  )
  useEffect(() => void refresh(), [refresh])

  /** `work` returns what the user should know afterwards. */
  const change = async (work: () => Promise<unknown>) => {
    setTold(null)
    setProblem(null)
    try {
      const result = await work()
      setTold(typeof result === 'string' ? result : null)
      setEditing(null)
    } catch (error) {
      setProblem(describe(error))
    }
    await refresh()
  }
  const remove = (story: Story) => {
    const question = `Delete “${story.name}” with everything you wrote in it? This cannot be undone.`
    if (!window.confirm(question)) return
    void change(async () => {
      await api.deleteStory(story.id)
      props.onDeleted(story)
    })
  }

  return (
    <Modal title="Stories" onClose={props.onClose}>
      <p>
        Roleplay and stories that you tell together. Each has a memory of its own: nothing in it is taken for something
        about you, and she cannot do anything on the laptop meanwhile.
      </p>
      {editing ? (
        <Editor
          start={editing}
          onSave={(story) => void change(() => api.saveStory(story))}
          onCancel={() => setEditing(null)}
        />
      ) : (
        <ul className="folders notes">
          {stories?.map((story) => (
            <li key={story.id}>
              <span>
                {story.name}
                <small>{story.characters || story.setting || 'Nothing described yet'}</small>
              </span>
              <button className="primary" aria-label={`Play ${story.name}`} onClick={() => props.onPlay(story, !story.conversations.length)}>
                {story.conversations.length ? 'Go on' : 'Begin'}
              </button>
              {story.conversations.length > 0 && (
                <button aria-label={`New part of ${story.name}`} onClick={() => props.onPlay(story, true)}>New part</button>
              )}
              <button aria-label={`Change ${story.name}`} onClick={() => setEditing(story)}>Change</button>
              <button
                aria-label={`Save ${story.name} to a file`}
                onClick={() => void change(async () => `Saved in ${await api.exportStory(story.id)}`)}
              >
                Save to a file
              </button>
              <button aria-label={`Delete ${story.name}`} onClick={() => remove(story)}>Delete</button>
            </li>
          ))}
          {stories?.length === 0 && <li>None yet</li>}
        </ul>
      )}
      {told && <p role="status">{told}</p>}
      {problem && <p role="alert">{problem}</p>}
      {!editing && (
        <div className="actions">
          <button onClick={() => setEditing(EMPTY)}>New story</button>
          <button className="primary" onClick={props.onClose}>Close</button>
        </div>
      )}
    </Modal>
  )
}
