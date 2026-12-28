import { useCallback, useEffect, useState, type ChangeEvent } from 'react'
import { ApiError, describe, INSTRUCTIONS_CHANGED, type Amount, type Api, type ConversationSettings, type Profile, type Prompt, type PromptVersion } from './api'
import { Check, Fold } from './Fold'

const SLIDERS: [keyof ConversationSettings & ('humour' | 'directness' | 'formality'), string, Record<Amount, string>][] = [
  ['humour', 'Humour', { less: 'Serious', normal: 'When it fits', more: 'Funny' }],
  ['directness', 'Directness', { less: 'Gentle', normal: 'Honest', more: 'Blunt' }],
  ['formality', 'Formality', { less: 'Very casual', normal: 'Natural', more: 'Formal' }],
]

function ProfileEditor(props: { start: Profile | null; onSave: (name: string, text: string) => void; onCancel: () => void }) {
  const [name, setName] = useState(props.start?.name ?? '')
  const [text, setText] = useState(props.start?.text ?? '')
  return (
    <form
      className="preference"
      onSubmit={(event) => {
        event.preventDefault()
        props.onSave(name, text)
      }}
    >
      <label>
        Name
        <input type="text" required maxLength={60} autoFocus value={name} onChange={(event) => setName(event.target.value)} />
      </label>
      <label>
        How she should be
        <textarea rows={6} required maxLength={4000} value={text} onChange={(event) => setText(event.target.value)} />
      </label>
      <div className="actions">
        <button type="button" onClick={props.onCancel}>Cancel</button>
        <button type="submit" className="primary">Save</button>
      </div>
    </form>
  )
}

function PromptEditor(props: { api: Api; prompt: Prompt; onChange: (text: string | null) => Promise<void> }) {
  const { api, prompt } = props
  const [text, setText] = useState(prompt.text)
  const [saved, setSaved] = useState(prompt.text)
  const [overtaken, setOvertaken] = useState(false)
  if (saved !== prompt.text) {
    // Luna changed it. What the user is writing at the moment must not get lost.
    setSaved(prompt.text)
    const writing = text.trim() !== saved && text.trim() !== prompt.text
    setOvertaken(writing)
    if (!writing) setText(prompt.text)
  }
  const [versions, setVersions] = useState<PromptVersion[] | null>(null)
  return (
    <div className="prompt">
      {prompt.own_is_newer && (
        <p>The app came with a newer text of its own. Yours is still used. “Use the app’s text” shows the new one.</p>
      )}
      <textarea aria-label={prompt.title} rows={prompt.name === 'custom' ? 9 : 14} spellCheck={false} value={text} onChange={(event) => setText(event.target.value)} />
      {overtaken && text.trim() !== prompt.text && (
        <p role="status">
          She changed this text while you were writing. Saving yours replaces hers.{' '}
          <button onClick={() => { setText(prompt.text); setOvertaken(false) }}>Show hers</button>
        </p>
      )}
      {prompt.keep.length > 0 && <p>Keep {prompt.keep.join(' and ')}: the app writes something there.</p>}
      <div className="actions">
        <button onClick={() => (versions ? setVersions(null) : void api.promptVersions(prompt.name).then(setVersions, () => setVersions([])))}>
          {versions ? 'Hide earlier versions' : 'Earlier versions'}
        </button>
        {prompt.changed && <button onClick={() => void props.onChange(null)}>Use the app’s text</button>}
        <button className="primary" disabled={text.trim() === prompt.text} onClick={() => void props.onChange(text)}>Save</button>
      </div>
      {versions && (
        <ul className="folders">
          {versions.map((version) => (
            <li key={version.id}>
              <span>
                {new Date(version.created_at).toLocaleString()}
                <small>{version.text === null ? 'The app’s text' : version.text.slice(0, 120)}</small>
              </span>
              <button onClick={() => setText(version.text ?? prompt.own)}>Show</button>
            </li>
          ))}
          {versions.length === 0 && <li>You have not changed this text yet</li>}
        </ul>
      )}
    </div>
  )
}

/** Custom instructions, personality, Freedom Mode and the instructions behind them. */
export function StylePage({ api }: { api: Api }) {
  const [settings, setSettings] = useState<ConversationSettings | null>(null)
  const [profiles, setProfiles] = useState<Profile[]>([])
  const [prompts, setPrompts] = useState<Prompt[]>([])
  const [editing, setEditing] = useState<Profile | 'new' | null>(null)
  const [shown, setShown] = useState('')
  const [told, setTold] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)

  const refresh = useCallback(
    () =>
      Promise.all([api.settings(), api.profiles(), api.prompts()]).then(
        ([current, all, texts]) => {
          setSettings(current.conversation)
          setProfiles(all)
          setPrompts(texts)
        },
        (error: unknown) => setProblem(describe(error)),
      ),
    [api],
  )
  useEffect(() => {
    void refresh()
    const again = () => void refresh()
    window.addEventListener(INSTRUCTIONS_CHANGED, again)
    return () => window.removeEventListener(INSTRUCTIONS_CHANGED, again)
  }, [refresh])

  /** `work` returns what the user should know afterwards. */
  const change = async (work: () => Promise<unknown>) => {
    setTold(null)
    setProblem(null)
    try {
      const result = await work()
      setTold(typeof result === 'string' ? result : null)
      setEditing(null)
      await refresh()
    } catch (error) {
      setProblem(describe(error))
    }
  }
  const set = (conversation: Partial<ConversationSettings>) => void change(() => api.changeSettings({ conversation }))
  const load = (event: ChangeEvent<HTMLInputElement>) => {
    const [file] = event.target.files ?? []
    event.target.value = ''
    if (!file) return
    void change(async () => {
      let content: unknown
      try {
        content = JSON.parse(await file.text())
      } catch {
        throw new ApiError('This file was not written by “Save to a file”.', 'invalid')
      }
      const { prompts: texts, profiles: people } = await api.importStyle(content)
      return `Taken over: ${texts} instructions and ${people} personalities.`
    })
  }
  const profile = profiles.find((p) => p.id === settings?.profile) ?? profiles[0]
  const prompt = prompts.find((p) => p.name === shown)
  const custom = prompts.find((p) => p.name === 'custom')

  return (
    <>
      {settings && profile && (
        <>
          {custom && (
            <>
              <h3>Custom instructions</h3>
              <p>
                What she always keeps in mind, except in stories. You can also say “add this as a rule”. It is sent to
                ChatGPT or Claude with each message, and does not change what she may do on this laptop.
              </p>
              <PromptEditor
                api={api}
                prompt={custom}
                onChange={(text) =>
                  change(async () => {
                    await api.changePrompt(custom.name, text)
                    return 'Saved. It counts from your next message on.'
                  })
                }
              />
            </>
          )}
          <label className="setting">
            Personality
            <select value={profile.id} onChange={(event) => set({ profile: event.target.value })}>
              {profiles.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
          </label>
          {editing ? (
            <ProfileEditor
              start={editing === 'new' ? null : editing}
              onSave={(name, text) =>
                void change(async () => {
                  const saved = await api.saveProfile(name, text, editing === 'new' ? null : editing.id)
                  if (editing === 'new') await api.changeSettings({ conversation: { profile: saved.id } })
                })
              }
              onCancel={() => setEditing(null)}
            />
          ) : (
            <>
              <p className="quote">{profile.text}</p>
              <div className="actions">
                {profile.built_in && profile.changed && (
                  <button onClick={() => void change(() => api.deleteProfile(profile.id))}>Undo my changes</button>
                )}
                {!profile.built_in && (
                  <button
                    onClick={() => {
                      if (window.confirm(`Delete the personality “${profile.name}”?`)) void change(() => api.deleteProfile(profile.id))
                    }}
                  >
                    Delete
                  </button>
                )}
                <button onClick={() => setEditing(profile)}>Change</button>
                <button onClick={() => setEditing('new')}>New personality</button>
              </div>
            </>
          )}
          <div className="sliders">
            {SLIDERS.map(([key, title, names]) => (
              <label key={key}>
                {title}
                <select value={settings[key]} onChange={(event) => set({ [key]: event.target.value as Amount })}>
                  {(Object.keys(names) as Amount[]).map((amount) => (
                    <option key={amount} value={amount}>{names[amount]}</option>
                  ))}
                </select>
              </label>
            ))}
          </div>
          <Check
            on={settings.freedom}
            onChange={(freedom) => set({ freedom })}
            hint="Open talk about every subject for adults, without lectures. ChatGPT and Claude keep rules of their own, and what she may do on this laptop stays the same."
          >
            Conversational Freedom Mode
          </Check>
          <Fold title="Her exact instructions" about="For experts: every text she is given, and saving all of it to a file.">
          <p>Every version is kept, and an update of the app never replaces yours.</p>
          <select aria-label="Instructions" value={shown} onChange={(event) => setShown(event.target.value)}>
            <option value="">Choose a text</option>
            {prompts.filter((p) => p !== custom).map((p) => (
              <option key={p.name} value={p.name}>{p.title}{p.changed ? ' (changed)' : ''}</option>
            ))}
          </select>
          {prompt && (
            <PromptEditor
              key={`${prompt.name} ${prompt.text}`}
              api={api}
              prompt={prompt}
              onChange={(text) => change(() => api.changePrompt(prompt.name, text))}
            />
          )}
      <div className="actions">
        <label className="file">
          Load from a file
          <input type="file" accept=".json" onChange={load} />
        </label>
        <button onClick={() => void change(async () => `Saved in ${await api.exportStyle()}`)}>Save to a file</button>
      </div>
          </Fold>
        </>
      )}
      {told && <p role="status">{told}</p>}
      {problem && <p role="alert">{problem}</p>}
    </>
  )
}
