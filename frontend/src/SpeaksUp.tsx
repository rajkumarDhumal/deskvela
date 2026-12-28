import { useCallback, useEffect, useRef, useState } from 'react'
import { describe, type Api, type SpeaksUp, type SpeaksUpSettings } from './api'
import type { SpeaksUpNotice } from './backend'
import { Check } from './Fold'
import { luna } from './luna'

/** Shows and says a notice once, as soon as nobody talks and no reply is running. The backend keeps
 *  it until it hears that it was told, so one that could not be told is not lost. */
export function useSpeaksUp(api: Api, notice: SpeaksUpNotice | null | undefined, wait: boolean, say: (text: string) => void): void {
  const told = useRef('')
  const latest = useRef(notice)
  const speak = useRef(say)
  useEffect(() => {
    latest.current = notice
    speak.current = say
  })
  const key = notice?.key
  useEffect(() => {
    const now = latest.current
    if (!key || !now || wait || told.current === key) return
    told.current = key
    luna.moment(now.state === 'waiting' ? 'unclear' : 'done', now.say)
    speak.current(now.say)
    api.noticeTold(key).catch(() => undefined) // the backend is gone, and so is the notice
  }, [api, key, wait])
}

const KINDS = {
  claude_code: ['Claude Code', 'When it is finished in VS Code, or waits for you.'],
  battery: ['Battery low', 'At 20 and at 10 percent, once until it was charged again.'],
  plans: ['Unfinished work', 'A job with several steps that nobody touched for 4 hours, then after 2 and 7 days.'],
  prompts: ['Prompts that wait', 'She prepared a prompt for something that she cannot do yet, and it needs your yes.'],
} as const
const LIMITS = [1, 2, 3, 4, 6, 10, 20]

/** What she tells by herself, and when she stays quiet. */
export function SpeaksUpPage({ api }: { api: Api }) {
  const [found, setFound] = useState<SpeaksUp | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const refresh = useCallback(() => api.speaksUp().then(setFound, (error: unknown) => setProblem(describe(error))), [api])
  useEffect(() => void refresh(), [refresh])
  if (!found) return problem ? <p role="alert">{problem}</p> : <p>Loading…</p>

  const change = async (work: Promise<unknown>) => {
    setProblem(null)
    try {
      await work
    } catch (error) {
      setProblem(describe(error))
    }
    await refresh()
  }
  const save = (speaks_up: Partial<SpeaksUpSettings>) => void change(api.changeSettings({ speaks_up }))
  const choose = (kind: keyof typeof KINDS, on: boolean) =>
    kind === 'claude_code' ? void change(api.setTools({ claude_code_news: on })) : save({ [kind]: on })
  const time = (name: 'quiet_from' | 'quiet_to', label: string) => (
    <label className="setting">
      {label}
      <input
        type="time"
        value={found[name]}
        disabled={!found.enabled || !found.quiet_hours}
        onChange={(event) => event.target.value && save({ [name]: event.target.value })}
      />
    </label>
  )

  return (
    <>
      <Check
        on={found.enabled}
        onChange={(enabled) => save({ enabled })}
        hint="One short sentence, read aloud while voice is on. It costs nothing and sends nothing. You can also say “be quiet for an hour”, “you can speak up again”, “stop telling me about the battery” or “what did you want to tell me?”."
      >
        She speaks up first
      </Check>
      <h3>What she tells you</h3>
      {(Object.keys(KINDS) as (keyof typeof KINDS)[]).map((kind) => (
        <Check key={kind} on={found[kind]} disabled={!found.enabled} onChange={(on) => choose(kind, on)} hint={KINDS[kind][1]}>
          {KINDS[kind][0]}
        </Check>
      ))}
      <h3>When she stays quiet</h3>
      <p>
        Always during games and full-screen programs, while the screen is locked, while you talk and while she answers. She
        tells you afterwards what is still true. Reminders and timers always come on time.
      </p>
      <Check on={found.quiet_hours} disabled={!found.enabled} onChange={(quiet_hours) => save({ quiet_hours })}>
        Quiet hours
      </Check>
      {time('quiet_from', 'From')}
      {time('quiet_to', 'Until')}
      <label className="setting">
        At most in one hour
        <select
          value={found.most_per_hour}
          disabled={!found.enabled}
          onChange={(event) => save({ most_per_hour: Number(event.target.value) })}
        >
          {[...new Set([...LIMITS, found.most_per_hour])].sort((a, b) => a - b).map((most) => (
            <option key={most} value={most}>{most === 1 ? '1 notice' : `${most} notices`}</option>
          ))}
        </select>
      </label>
      <p>A low battery is told even if the limit is reached.</p>
      <div className="row">
        {found.until ? (
          <button onClick={() => void change(api.beQuiet(0))}>Speak up again (quiet until {found.until})</button>
        ) : (
          <button onClick={() => void change(api.beQuiet(60))}>Be quiet for an hour</button>
        )}
      </div>
      {problem && <p role="alert">{problem}</p>}
      {found.held.length > 0 && (
        <>
          <h3>Not told yet</h3>
          <ul>{found.held.map((say) => <li key={say}>{say}</li>)}</ul>
        </>
      )}
      <h3>Told in the last 24 hours</h3>
      <ul className="log">
        {found.said.map((one) => (
          <li key={one.at + one.say}>
            <time>{new Date(one.at).toLocaleString()}</time>
            <span>{one.say}</span>
          </li>
        ))}
        {found.said.length === 0 && <li>Nothing</li>}
      </ul>
    </>
  )
}
