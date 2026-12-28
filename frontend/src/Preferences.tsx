import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { ApiError, type Api, type Field, type Preference, type Preferences, type Step } from './api'

const TOOLS: Record<string, string> = {
  open: 'Open something',
  arrange_window: 'Arrange a window',
  close_window: 'Close a window',
  sound: 'Sound and media',
  screens: 'Screens and brightness',
  windows_setting: 'Windows setting',
  power: 'Power',
}
const LABELS: Record<string, string> = {
  what: 'What', using: 'With this program', to: 'Position', place: 'Position',
  change: 'Louder or brighter by', page: 'Settings page', wifi: 'Wi-Fi',
}
const HINTS: Record<string, string> = {
  screen: 'laptop, monitor or other', what: 'Program, file, folder or website',
}
const EMPTY_STEP: Step = { tool: 'open', arguments: {} }
const EMPTY: Preference = {
  id: '', name: '', when_opened: true, text: '', steps: [EMPTY_STEP],
}
const explain = (reason: unknown) =>
  reason instanceof ApiError ? reason.message : 'The backend did not answer.'
const readable = (text: string) => {
  const words = text.replaceAll('_', ' ')
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/** One value of a step. An empty one is left out, so the app does not touch it. */
function Value(props: {
  name: string
  field: Field
  value: unknown
  onChange: (value: unknown) => void
}) {
  const { name, field, value, onChange } = props
  const kinds = [field, ...(field.anyOf ?? [])]
  const words = kinds.flatMap((kind) => kind.enum ?? [])
  const isSwitch = kinds.some((kind) => kind.type === 'boolean')
  const isNumber = kinds.some((kind) => kind.type === 'integer')
  const options = isSwitch ? ['on', 'off'] : words
  const shown = isSwitch && value !== undefined ? (value ? 'on' : 'off') : String(value ?? '')
  const change = (text: string) => {
    if (text === '') onChange(undefined)
    else onChange(isSwitch ? text === 'on' : isNumber ? Number(text) : text)
  }
  return (
    <label>
      {LABELS[name] ?? readable(name)}
      {options.length > 0 ? (
        <select value={shown} onChange={(event) => change(event.target.value)}>
          <option value="">–</option>
          {options.map((option) => (
            <option key={option} value={option}>
              {readable(option)}
            </option>
          ))}
        </select>
      ) : (
        <input
          type={isNumber ? 'number' : 'text'}
          placeholder={HINTS[name]}
          value={shown}
          onChange={(event) => change(event.target.value)}
        />
      )}
    </label>
  )
}

function Editor(props: {
  start: Preference
  tools: Preferences['tools']
  onSave: (changed: Preference) => Promise<boolean>
  onCancel: () => void
}) {
  const [draft, setDraft] = useState(props.start)
  const setStep = (index: number, step: Step) =>
    setDraft({ ...draft, steps: draft.steps.map((old, i) => (i === index ? step : old)) })
  const save = (event: FormEvent) => {
    event.preventDefault()
    const name = draft.when_opened ? String(draft.steps[0]?.arguments.what ?? '') : draft.name
    void props.onSave({ ...draft, name: name.slice(0, 80) })
  }

  return (
    <form className="preference" onSubmit={save}>
      <label>
        When
        <select
          value={draft.when_opened ? 'opened' : 'said'}
          onChange={(event) => {
            const opened = event.target.value === 'opened'
            const first = draft.steps.find((step) => step.tool === 'open') ?? EMPTY_STEP
            setDraft({ ...draft, when_opened: opened, steps: opened ? [first] : draft.steps })
          }}
        >
          <option value="opened">I open this</option>
          <option value="said">I say certain words</option>
        </select>
      </label>
      {!draft.when_opened && (
        <label>
          The words
          <input
            type="text"
            placeholder="Such as work mode"
            value={draft.name}
            onChange={(event) => setDraft({ ...draft, name: event.target.value })}
          />
        </label>
      )}
      {draft.steps.map((step, index) => (
        <fieldset key={index}>
          {!draft.when_opened && (
            <div className="row">
              <select
                aria-label={`Step ${index + 1}`}
                value={step.tool}
                onChange={(event) => setStep(index, { tool: event.target.value, arguments: {} })}
              >
                {Object.keys(props.tools).map((tool) => (
                  <option key={tool} value={tool}>
                    {TOOLS[tool] ?? readable(tool)}
                  </option>
                ))}
              </select>
              {draft.steps.length > 1 && (
                <button
                  type="button"
                  onClick={() =>
                    setDraft({ ...draft, steps: draft.steps.filter((_, i) => i !== index) })
                  }
                >
                  Remove step
                </button>
              )}
            </div>
          )}
          {Object.entries(props.tools[step.tool]?.properties ?? {}).map(([name, field]) => (
            <Value
              key={`${step.tool} ${name}`}
              name={name}
              field={field}
              value={step.arguments[name]}
              onChange={(value) => {
                const others = Object.entries(step.arguments).filter(([key]) => key !== name)
                const changed = value === undefined ? others : [...others, [name, value]]
                setStep(index, { ...step, arguments: Object.fromEntries(changed) as Step['arguments'] })
              }}
            />
          ))}
        </fieldset>
      ))}
      <div className="actions">
        {!draft.when_opened && (
          <button
            type="button"
            onClick={() => setDraft({ ...draft, steps: [...draft.steps, EMPTY_STEP] })}
          >
            Add step
          </button>
        )}
        <button type="button" onClick={props.onCancel}>
          Cancel
        </button>
        <button type="submit" className="primary">
          Save
        </button>
      </div>
    </form>
  )
}

/** What the user wants each time: everything that is saved, to change or delete. */
export function PreferenceSettings({ api }: { api: Api }) {
  const [saved, setSaved] = useState<Preferences | null>(null)
  const [editing, setEditing] = useState<Preference | null>(null)
  const [error, setError] = useState<string | null>(null)

  const refresh = useCallback(
    () => api.preferences().then(setSaved, (reason: unknown) => setError(explain(reason))),
    [api],
  )
  useEffect(() => void refresh(), [refresh])

  const change = async (what: Promise<void>) => {
    setError(null)
    try {
      await what
      setEditing(null)
      return true
    } catch (reason) {
      setError(explain(reason))
      return false
    } finally {
      await refresh()
    }
  }

  return (
    <>
      <p>
        Just tell her, such as “when I say work mode, open VS Code and Brave side by side”. The list is sent to ChatGPT
        or Claude with your messages. Risky steps are still asked every time.
      </p>
      <ul className="folders">
        {saved?.preferences.map((each) => (
          <li key={each.id}>
            <span>{each.text}</span>
            <button aria-label={`Change ${each.name}`} onClick={() => setEditing(each)}>
              Change
            </button>
            <button
              aria-label={`Delete ${each.name}`}
              onClick={() => void change(api.deletePreference(each.id))}
            >
              Delete
            </button>
          </li>
        ))}
        {saved?.preferences.length === 0 && <li>None yet</li>}
      </ul>
      {saved && !editing && <button onClick={() => setEditing(EMPTY)}>Add a preference</button>}
      {saved && editing && (
        <Editor
          key={editing.id}
          start={editing}
          tools={saved.tools}
          onSave={(changed) => change(api.savePreference(changed))}
          onCancel={() => setEditing(null)}
        />
      )}
      {error && <p role="alert">{error}</p>}
    </>
  )
}
