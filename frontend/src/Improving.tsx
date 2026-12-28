import { useEffect, useState } from 'react'
import type { Api, SentPrompt } from './api'
import { Check, Fold } from './Fold'

/** Told when the switch may have changed, so that every place shows the same. */
export const MODE_CHANGED = 'self-improvement-changed'
const STATES: Record<SentPrompt['state'], string> = {
  sending: 'not known whether it was sent',
  arrived: 'arrived',
  unconfirmed: 'sent, but not seen in a chat',
  'not sent': 'not sent',
}
// The summary of such a step, as backend/app/tools/coding.py writes it.
const SENT = 'Self-improvement: ask '

/** What the pop-up says once a prompt went out without a question, or null. */
export function sentAlone(action: { tool?: string; state: string; summary: string }): string | null {
  if (action.tool !== 'tell_claude_code' || action.state !== 'done' || !action.summary.startsWith(SENT)) return null
  return `Self-improvement: asked ${action.summary.slice(SENT.length)}`
}

/** The switch, and what was sent while it was on. */
export function SelfImprovement(props: { api: Api; on: boolean; disabled: boolean; onChange: (on: boolean) => void }) {
  const { api, on, disabled, onChange } = props
  const [sent, setSent] = useState<SentPrompt[] | null>(null)
  useEffect(() => {
    api.sentPrompts().then(setSent, () => setSent(null))
  }, [api, on])
  return (
    <>
      <Check
        on={on}
        disabled={disabled}
        onChange={onChange}
        hint="She sends prompts about this app to Claude Code without asking, and shows what she sent. A misheard sentence or a trick text on a website could so change her program before you see it, so only leave this on while you want that."
      >
        Self-improvement mode
      </Check>
      <Fold title="What self-improvement mode does not ask">
        <p>
          No prompt about this app is asked, also not about deleting or security, after she read a website or file, or
          to answer Claude Code’s own questions. Other projects are always asked, and she still asks before restarting
          herself, unless you asked for the restart in advance. To turn it off, click here or in the chat window, or say
          “turn off self-improvement mode”.
        </p>
      </Fold>
      {sent !== null && sent.length > 0 && (
        <Fold title={`Prompts she sent by herself (${sent.length})`}>
          <ul className="log">
            {sent.map((entry) => (
              <li key={entry.id}>
                <time>{new Date(entry.sent_at).toLocaleString()}</time>
                <span>
                  {entry.prompt} <em>· {STATES[entry.state]}</em>
                  {entry.replaced && <em> · replaced what was in the prompt: “{entry.replaced}”</em>}
                </span>
              </li>
            ))}
          </ul>
        </Fold>
      )}
    </>
  )
}

/** Always in sight while the mode is on, with the quick way out. */
export function ImprovingLine({ api }: { api: Api }) {
  const [on, setOn] = useState(false)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    const look = () => void api.toolStatus().then((status) => setOn(status.self_improvement), () => undefined)
    look()
    window.addEventListener(MODE_CHANGED, look)
    return () => window.removeEventListener(MODE_CHANGED, look)
  }, [api])
  if (!on) return null
  const turnOff = () =>
    void api.setTools({ self_improvement: false }).then(
      () => {
        setFailed(false)
        window.dispatchEvent(new Event(MODE_CHANGED))
      },
      () => setFailed(true),
    )
  return (
    <p className="improving-line">
      Self-improvement mode is on. <button onClick={turnOff}>Turn off</button>
      {failed && <span role="alert"> That did not work. Please try again.</span>}
    </p>
  )
}
