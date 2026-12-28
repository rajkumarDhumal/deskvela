import { useEffect, useState } from 'react'
import {
  ApiError,
  type Api,
  type Approval,
  type ChatGptStatus,
  type CloudChange,
  type CloudStatus,
  type CloudUsage,
  type Mode,
  type ServiceStatus,
} from './api'
import { Modal } from './Modal'

const WINDOWS: [string, string][] = [
  ['five_hour', '5 hours'],
  ['seven_day', 'week'],
  ['thirty_day', 'month'],
]

function planUse(name: string, status: ServiceStatus, usage: CloudUsage | undefined) {
  const used = WINDOWS.flatMap(([key, label]) => {
    const window = status.allowance?.[key]
    return window ? [`${window.used_percent}% of ${label}`] : []
  })
  const limits = used.length > 0 ? `${used.join(', ')} used` : 'use is shown after the first reply'
  return `${name} plan: ${limits}${usage ? ` · replies this month: ${usage.replies}` : ''}`
}

interface Props {
  api: Api
  status: CloudStatus
  chatgpt: ChatGptStatus
  page?: boolean // a page of the settings instead of the bar at the top
}

/** Chooses who answers. Each service stays off until the user has read and accepted what it means. */
export function CloudControls({ api, status, chatgpt, page = false }: Props) {
  const [asking, setAsking] = useState<Mode | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [usage, setUsage] = useState<Record<string, CloudUsage>>({})
  const { mode } = status
  const usesChatGpt = mode === 'chatgpt'
  const handsOver = chatgpt.delegate && status.enabled
  const off = mode === 'local' || mode === 'auto' // answered by the local model, which is not offered (D43)
  const usesClaude = mode === 'cloud' || (usesChatGpt && handsOver)
  const anyEnabled = status.enabled || chatgpt.enabled
  // Changes after each reply from one of them.
  const allowance = JSON.stringify([status.allowance, chatgpt.allowance])

  useEffect(() => {
    if (anyEnabled) api.cloudUsage().then(setUsage, () => setUsage({}))
  }, [api, anyEnabled, allowance])

  const save = async (change: CloudChange) => {
    setAsking(null)
    setError(null)
    try {
      await api.setCloud(change)
    } catch (reason) {
      setError(reason instanceof ApiError ? reason.message : 'The backend did not answer.')
    }
  }
  const choose = (wanted: Mode) => {
    const accepted =
      wanted === 'local' || (wanted === 'chatgpt' ? chatgpt.enabled : status.enabled)
    if (accepted) void save({ routing: { mode: wanted } })
    else setAsking(wanted)
  }
  const confirm = usesChatGpt ? chatgpt.confirm : status.confirm

  return (
    <div className={page ? 'answers' : 'bar'}>
      <label>
        Answered by{' '}
        <select value={off ? 'local' : mode} onChange={(event) => choose(event.target.value as Mode)}>
          <option value="chatgpt">ChatGPT</option>
          <option value="cloud">Claude</option>
          <option value="local">Nobody (off)</option>
        </select>
      </label>
      {off ? (
        <span>Nothing is sent</span>
      ) : (
        <>
          {usesChatGpt ? (
            <label>
              <input
                type="checkbox"
                checked={handsOver}
                onChange={(event) => {
                  if (event.target.checked && !status.enabled) setAsking('chatgpt')
                  else void save({ chatgpt: { delegate: event.target.checked } })
                }}
              />
              Hands hard tasks to Claude
            </label>
          ) : (
            <select
              aria-label="Claude model"
              value={status.model}
              onChange={(event) => void save({ cloud: { model: event.target.value } })}
            >
              <option value="haiku">Claude Haiku, fastest</option>
              <option value="sonnet">Claude Sonnet</option>
              <option value="opus">Claude Opus, strongest</option>
            </select>
          )}
          {!usesChatGpt && status.model !== 'opus' && (
            <label title="Uses more of your Claude plan. Quick requests stay with the model you chose.">
              <input
                type="checkbox"
                checked={status.opus_for_hard}
                onChange={(event) => void save({ cloud: { opus_for_hard: event.target.checked } })}
              />
              Opus for harder requests
            </label>
          )}
          <label>
            Effort{' '}
            {usesChatGpt ? (
              <select
                value={chatgpt.effort}
                onChange={(event) => void save({ chatgpt: { thinking: event.target.value } })}
              >
                {['low', 'medium', 'high'].map((level) => (
                  <option key={level}>{level}</option>
                ))}
              </select>
            ) : (
              <select
                value={status.effort}
                onChange={(event) => void save({ cloud: { effort: event.target.value } })}
              >
                {['auto', 'low', 'medium', 'high', 'xhigh', 'max'].map((level) => (
                  <option key={level}>{level}</option>
                ))}
              </select>
            )}
          </label>
          <label>
            <input
              type="checkbox"
              checked={confirm === 'always'}
              onChange={(event) => {
                const change = { confirm: event.target.checked ? 'always' : 'when_needed' } as const
                void save(usesChatGpt ? { chatgpt: change } : { cloud: change })
              }}
            />
            Always ask before sending
          </label>
          {usesChatGpt && !chatgpt.installed && <span role="alert">Codex is not installed</span>}
          {usesClaude && !status.installed && (
            <span role="alert">Claude Code is not installed</span>
          )}
          <span className="end">
            {[
              ...(usesChatGpt ? [planUse('ChatGPT', chatgpt, usage['chatgpt-codex'])] : []),
              ...(usesClaude ? [planUse('Claude', status, usage['claude-cli'])] : []),
            ].join(' · ')}
          </span>
        </>
      )}
      {error && <span role="alert">{error}</span>}
      {asking === 'chatgpt' && (
        <ChatGptConsent
          alsoSent={chatgpt.also_sent}
          onClose={() => setAsking(null)}
          onAccept={(claude) =>
            void save({
              routing: { mode: 'chatgpt' },
              chatgpt: { enabled: true, delegate: claude },
              ...(claude ? { cloud: { enabled: true } } : {}),
            })
          }
        />
      )}
      {asking === 'cloud' && (
        <ClaudeConsent
          onClose={() => setAsking(null)}
          onAccept={() => void save({ routing: { mode: 'cloud' }, cloud: { enabled: true } })}
        />
      )}
    </div>
  )
}

const CLAUDE_ADDS =
  'Claude Code also adds your account’s email address, your Windows version and the date to each ' +
  'request. The app cannot remove these.'

function ClaudeConsent({ onClose, onAccept }: { onClose: () => void; onAccept: () => void }) {
  return (
    <Modal title="Turn on Claude?" onClose={onClose}>
      <p>
        Messages answered by Claude leave this laptop and go to Anthropic. They use the subscription
        you are signed in to in Claude Code, and count towards its limits.
      </p>
      <ul>
        <li>
          Your messages, and what the assistant reads in approved folders and windows to answer
          them, are sent without asking. This includes pictures of windows, and earlier messages.
          Passwords are not left out. With “Always ask before sending” you are asked first.
        </li>
        <li>{CLAUDE_ADDS}</li>
        <li>Choosing “Nobody (off)” blocks all of this again at any time.</li>
      </ul>
      <div className="actions">
        <button onClick={onClose}>Cancel</button>
        <button className="primary" onClick={onAccept}>
          Turn on Claude
        </button>
      </div>
    </Modal>
  )
}

const list = (items: string[]) => new Intl.ListFormat('en').format(items)

function ChatGptConsent(props: {
  alsoSent: string[]
  onClose: () => void
  onAccept: (claude: boolean) => void
}) {
  const { alsoSent, onClose, onAccept } = props
  const [claude, setClaude] = useState(true)
  return (
    <Modal title="Turn on ChatGPT?" onClose={onClose}>
      <p>
        Your messages leave this laptop and go to OpenAI. They use the ChatGPT plan you are signed in
        to in Codex, and count towards its limits.
      </p>
      <ul>
        <li>
          Your messages, and what the assistant reads in approved folders and windows to answer
          them, are sent without asking. This includes pictures of windows, and earlier messages.
          Passwords are not left out. With “Always ask before sending” you are asked first.
        </li>
        <li>
          Codex also adds {list(alsoSent)}. The app cannot remove these.
        </li>
        <li>
          OpenAI may use conversations to improve its models, depending on the data controls in your
          ChatGPT settings.
        </li>
        <li>Choosing “Nobody (off)” blocks all of this again at any time.</li>
      </ul>
      <label>
        <input
          type="checkbox"
          checked={claude}
          onChange={(event) => setClaude(event.target.checked)}
        />{' '}
        Let ChatGPT hand hard tasks to Claude
      </label>
      {claude && (
        <p>
          Then ChatGPT decides which tasks go to Claude. Your message and what Claude needs from the
          conversation are sent to Anthropic without asking again, and use your Claude plan. Claude’s
          answer goes to ChatGPT too, with whatever it quotes from your files. {CLAUDE_ADDS}
        </p>
      )}
      <div className="actions">
        <button onClick={onClose}>Cancel</button>
        <button className="primary" onClick={() => onAccept(claude)}>
          {claude ? 'Turn on ChatGPT and Claude' : 'Turn on ChatGPT'}
        </button>
      </div>
    </Modal>
  )
}

const ROLES = { system: 'Instructions', user: 'You', assistant: 'Assistant', tool: 'Tool result' }

/** Shows exactly what would leave the laptop. Nothing has been sent while this is open. */
export function ApprovalDialog(props: {
  approval: Approval
  onSend: () => void
  onCancel: () => void
}) {
  const { approval, onSend, onCancel } = props
  return (
    <Modal title={`Send this to ${approval.service}?`} onClose={onCancel}>
      <ul>
        {approval.reasons.map((reason) => (
          <li key={reason}>{reason}</li>
        ))}
      </ul>
      <ol className="preview" tabIndex={0} aria-label="Everything that would be sent">
        {approval.messages.map((message, index) => (
          <li key={index}>
            <strong>{ROLES[message.role]}</strong>
            {message.content}
          </li>
        ))}
      </ol>
      <p>
        {approval.service} also gets {list(approval.also_sent)}.
        {approval.passes_on && ' It can pass on to Claude what a hard task needs.'}
      </p>
      <div className="actions">
        <button onClick={onCancel}>Cancel</button>
        <button className="primary" onClick={onSend}>
          Send to {approval.service}
        </button>
      </div>
    </Modal>
  )
}
