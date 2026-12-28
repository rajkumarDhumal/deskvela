import { useCallback, useEffect, useState, type FormEvent } from 'react'
import {
  ApiError,
  type Action,
  type Api,
  type Decision,
  type LoggedAction,
  type ToolChange,
  type ToolStatus,
} from './api'
import { BrowserSettings } from './Browser'
import { Check, Fold } from './Fold'
import { MODE_CHANGED, SelfImprovement } from './Improving'
import { LevelChoice } from './Level'

const STATES: Record<Action['state'], string> = {
  waiting: 'Needs your approval',
  running: 'Running…',
  done: 'Done',
  failed: 'Did not work',
  declined: 'Declined',
  stopped: 'Stopped',
  interrupted: 'Interrupted',
}
const CHOICES: Record<Decision, string> = {
  allow: 'Allow',
  allow_reads: 'Allow all reading for this reply',
  allow_app: 'Allow for this task',
  decline: 'Decline',
}
const sharedWith = (entry: LoggedAction) => [
  ...(entry.sent_to_openai ? ['ChatGPT'] : []),
  ...(entry.sent_to_cloud ? ['Claude'] : []),
]
const explain = (reason: unknown) =>
  reason instanceof ApiError ? reason.message : 'The backend did not answer.'

/** One thing the assistant did or wants to do. While it waits, nothing has happened. */
export function ActionCard(props: { api: Api; action: Action; reading?: boolean; onRead?: () => void }) {
  const { api, action, reading = false, onRead } = props
  const [sent, setSent] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const decide = async (decision: Decision) => {
    setSent(true)
    setError(null)
    try {
      await api.decide(action.id, decision)
    } catch (reason) {
      setError(explain(reason))
    } finally {
      setSent(false)
    }
  }

  if (action.state !== 'waiting') {
    return (
      <li className={`action ${action.state}`}>
        {action.result ? (
          <details>
            <summary>
              {action.summary} <em>{STATES[action.state]}</em>
            </summary>
            <pre>{action.result}</pre>
          </details>
        ) : (
          <span>
            {action.summary} <em>{STATES[action.state]}</em>
          </span>
        )}
      </li>
    )
  }
  const title = action.title || action.summary
  const notes = action.notes?.filter((note) => note !== action.warn) ?? []
  const hasMore = !!action.detail || !!action.image || notes.length > 0 || title !== action.summary
  const about = (
    <>
      {action.detail && (
        <pre tabIndex={0} aria-label="Exactly what it will do">
          {action.detail}
        </pre>
      )}
      {action.image && <img src={action.image} alt="What the assistant would use" />}
      {notes.map((note) => (
        <p key={note}>{note}</p>
      ))}
    </>
  )
  return (
    <li className="action waiting" role="group" aria-label={action.in_full ? action.summary : STATES.waiting}>
      {!action.in_full && <strong>{title}</strong>}
      {action.warn && <p>{action.warn}</p>}
      {action.in_full ? about : hasMore && (
        <details>
          <summary>Details</summary>
          {title !== action.summary && <p>{action.summary}</p>}
          {about}
        </details>
      )}
      <div className="actions">
        {action.in_full && onRead && <button onClick={onRead}>{reading ? 'Stop reading' : 'Read aloud'}</button>}
        {action.choices?.map((choice) => (
          <button key={choice} disabled={sent} onClick={() => void decide(choice)}>
            {CHOICES[choice]}
          </button>
        ))}
      </div>
      {error && <p role="alert">{error}</p>}
    </li>
  )
}

function useTools(api: Api) {
  const [status, setStatus] = useState<ToolStatus | null>(null)
  const [error, setError] = useState<string | null>(null)
  const refresh = useCallback(
    () => api.toolStatus().then(setStatus).catch((reason: unknown) => setError(explain(reason))),
    [api],
  )
  useEffect(() => void refresh(), [refresh])
  const save = async (change: ToolChange) => {
    setError(null)
    try {
      await api.setTools(change)
      await refresh()
      window.dispatchEvent(new Event(MODE_CHANGED))
      return true
    } catch (reason) {
      setError(explain(reason))
      return false
    }
  }
  return { status, error, save }
}

/** What the assistant may use, and how much of it. */
export function ToolsPage({ api }: { api: Api }) {
  const { status, error, save } = useTools(api)
  if (!status) return error ? <p role="alert">{error}</p> : <p>Loading…</p>
  return (
    <>
      <Check on={status.enabled} onChange={(enabled) => void save({ enabled })}>
        Let her use this laptop
      </Check>
      <Check on={status.apps} disabled={!status.enabled} onChange={(apps) => void save({ apps })}>
        Include programs, windows, sound and Windows settings
      </Check>
      <Check
        on={status.shared_view}
        disabled={!status.enabled || !status.apps}
        onChange={(shared_view) => void save({ shared_view })}
        hint="Each message also carries the names of the visible windows, what the mouse is on and the text you selected. It goes to ChatGPT or Claude. Never password programs, sign-in pages, private windows or games."
      >
        She sees what I see
      </Check>
      <LevelChoice level={status.level} disabled={!status.enabled} onChange={(level) => void save({ level })} />
      {status.confirms_all && (
        <p>
          “Always ask before sending” is on under General. So she also asks before she reads files, windows and websites.
        </p>
      )}
      {error && <p role="alert">{error}</p>}
      <Fold title="Approved folders" about="The folders whose files she may use.">
        <Folders status={status} save={save} />
      </Fold>
      {status.enabled && (
        <Fold lazy title="Websites in Brave" about="The connection to your browser, and the sites you trust.">
          <BrowserSettings api={api} />
        </Fold>
      )}
    </>
  )
}

function Folders({ status, save }: { status: ToolStatus; save: (change: ToolChange) => Promise<boolean> }) {
  const [folder, setFolder] = useState('')
  const paths = status.folders.map((f) => f.path)
  const add = async (event: FormEvent) => {
    event.preventDefault()
    const path = folder.trim().replace(/^"|"$/g, '') // Explorer's "Copy as path" adds quotes
    if (path && (await save({ folders: [...paths.filter((p) => p !== path), path] }))) setFolder('')
  }
  return (
    <>
      <p>
        She can only use files in these{status.level === 'full' && ', and in your personal folders such as Desktop, Documents and Downloads'}.
        Commands and programs can reach everything.
      </p>
      <ul className="folders">
        {status.folders.map((f) => (
          <li key={f.path}>
            <span>
              {f.full_path}
              {!f.usable && <em> Not found or not allowed</em>}
            </span>
            <button
              aria-label={`Remove ${f.full_path}`}
              onClick={() => void save({ folders: paths.filter((p) => p !== f.path) })}
            >
              Remove
            </button>
          </li>
        ))}
        {status.folders.length === 0 && <li>None</li>}
      </ul>
      <form onSubmit={(event) => void add(event)}>
        <input
          type="text"
          aria-label="Folder to approve"
          placeholder="Paste a folder’s path, such as D:\Reports"
          value={folder}
          onChange={(event) => setFolder(event.target.value)}
        />
        <button type="submit" disabled={!folder.trim()}>
          Approve folder
        </button>
      </form>
    </>
  )
}

/** How she works together with Claude Code in VS Code. */
export function ClaudeCodePage({ api }: { api: Api }) {
  const { status, error, save } = useTools(api)
  if (!status) return error ? <p role="alert">{error}</p> : <p>Loading…</p>
  const off = !status.enabled || !status.apps
  return (
    <>
      {off && <p>First let her use this laptop and its programs, under Permissions.</p>}
      <Check
        on={status.developer_mode}
        disabled={off}
        onChange={(developer_mode) => void save({ developer_mode })}
        hint="Shows how Claude Code is going, her full answers and the pages she reads, beside the code in VS Code. Say “show it” or “close it”."
      >
        Developer mode
      </Check>
      <SelfImprovement
        api={api}
        on={status.self_improvement}
        disabled={off}
        onChange={(self_improvement) => void save({ self_improvement })}
      />
      <p>Whether she tells you that Claude Code is finished: General, When she speaks up first.</p>
      {error && <p role="alert">{error}</p>}
    </>
  )
}

/** What the assistant did, newest first. */
export function ActionLog({ api }: { api: Api }) {
  const [log, setLog] = useState<LoggedAction[]>([])
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    api.actionLog().then(setLog, (reason: unknown) => setError(explain(reason)))
  }, [api])

  return (
    <>
      {error && <p role="alert">{error}</p>}
      <ul className="log">
        {log.map((entry) => (
          <li key={entry.id}>
            <time>{new Date(entry.created_at).toLocaleString()}</time>
            <span>
              {entry.summary} <em>· {STATES[entry.state]}</em>
              {entry.approved === 1 && <em> · you approved it</em>}
              {entry.spoken && <em> by voice: “{entry.spoken}”</em>}
              {entry.withheld === 1 ? (
                <em> · result not shared</em>
              ) : (
                sharedWith(entry).length > 0 &&
                (entry.state === 'done' || entry.state === 'failed') && (
                  <em> · shared with {sharedWith(entry).join(' and ')}</em>
                )
              )}
            </span>
          </li>
        ))}
        {log.length === 0 && <li>Nothing yet</li>}
      </ul>
    </>
  )
}
