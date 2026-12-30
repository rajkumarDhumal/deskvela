import { useEffect, useState, useSyncExternalStore } from 'react'
import type { FormEvent } from 'react'
import type { Api, Correction, HeardName, VoiceSettings, VoiceStatus } from './api'
import { Compare } from './Compare'
import { Check, Fold } from './Fold'
import { isHeadset, microphones, playSample, standardMicrophone } from './voice'
import type { VoiceSession, VoiceState } from './voiceSession'

const TO_READ = [
  'Good morning, please show me the files I worked on last week.',
  'Find the report about the kitchen and tell me what it costs.',
  'Yes, go ahead and send it, but only to the people on the list.',
  'I will be back in twenty minutes, so remind me about the meeting.',
  'Open the calculator and add up the numbers from both invoices.',
]
export const TALK_KEYS = 'Ctrl+Alt+L' // the same as in desktop/src/main.rs
const SPEEDS: [number, string][] = [
  [0.9, 'Slow'],
  [1.05, 'Normal'],
  [1.25, 'Fast'],
]

export function useVoice(session: VoiceSession): VoiceState {
  return useSyncExternalStore(session.subscribe, session.snapshot)
}

/** One line that says what voice is doing. */
export function VoiceLine({ state }: { state: VoiceState }) {
  if (state.problem) return <p className="voice-line problem">{state.problem}</p>
  if (state.phase === 'off') return null
  const doing =
    state.phase === 'starting'
      ? 'Starting voice…'
      : state.hearing
        ? 'Hearing somebody…'
        : state.asking
          ? 'Waiting for your answer.'
        : state.open || !state.nameNeeded
          ? 'Listening. Just talk.'
          : `Listening. Say “${state.name}” first, or press ${TALK_KEYS} and just talk.`
  return (
    <p className={`voice-line${state.hearing ? ' hearing' : ''}`} aria-live="off">
      <span className="dot ok" /> {doing} {state.note && <em>{state.note}</em>}
    </p>
  )
}

/** Teaches the user's voice and changes how the app listens and speaks. */
export function VoicePage({ api, session }: { api: Api; session: VoiceSession }) {
  const state = useVoice(session)
  const [status, setStatus] = useState<VoiceStatus | null>(null)
  const [found, setFound] = useState<string[]>([])
  const [error, setError] = useState(false)
  const [loading, setLoading] = useState(false)
  const on = state.phase === 'on'
  const better = isHeadset(status?.microphone ?? '') && found.find((name) => !isHeadset(name))

  useEffect(() => {
    api.voiceStatus().then(setStatus, () => setError(true))
  }, [api])
  useEffect(() => {
    // Without the permission, the names are empty.
    microphones().then((all) => setFound(all.map((d) => d.label).filter(Boolean)), () => setFound([]))
  }, [on])

  const save = async (change: Partial<VoiceSettings>, restart = false) => {
    setError(false)
    try {
      await api.setVoice(change)
      setStatus(await api.voiceStatus())
      if (restart) await session.restart()
    } catch {
      setError(true)
    }
  }
  const speed = status ? (status.speeds[status.voice] ?? status.speed) : 1
  const play = async (voice: string, speed: number) => {
    setLoading(true)
    setError(false)
    try {
      await playSample(() => api.voiceSample(voice, speed))
    } catch {
      setError(true)
    } finally {
      setLoading(false)
    }
  }
  // Leaving this page ends a lesson.
  useEffect(
    () => () => {
      if (session.snapshot().lesson) session.stopLearning()
    },
    [session],
  )

  return (
    <>
      {!on ? (
        <>
          <p>
            Your voice is understood on this laptop. Nothing you say to her is recorded or sent as sound. While voice
            is on, it uses 1 to 2.5 GB of memory.
          </p>
          {state.problem && <p role="alert">{state.problem}</p>}
          <button
            className="primary"
            disabled={state.phase === 'starting'}
            onClick={() => void session.start()}
          >
            {state.phase === 'starting' ? 'Starting…' : 'Turn on voice'}
          </button>
        </>
      ) : state.lesson ? (
        <Lesson lesson={state.lesson} name={state.name} hearing={state.hearing} />
      ) : state.learned ? (
        <p>
          Say “{state.name}” first, or press {TALK_KEYS} in any program and just talk. “Stop” ends speech and work.
        </p>
      ) : (
        <>
          <p>
            The app first has to know your voice, so that nobody else can allow things. You read five
            sentences aloud and say my name three times. Only a list of numbers about your voice is kept.
          </p>
          <button className="primary" onClick={() => session.learn()}>
            Teach it my voice
          </button>
        </>
      )}

      {status && !state.lesson && (
        <>
          <h3>Listening</h3>
          <label className="setting">
            Microphone
            <select
              value={found.includes(status.microphone) ? status.microphone : ''}
              onChange={(event) => void save({ microphone: event.target.value }, true)}
            >
              <option value="">Chosen by the app</option>
              {found.map((name) => (
                <option key={name}>{name}</option>
              ))}
            </select>
          </label>
          {better && (
            <div role="note">
              <p>
                With the microphone of Bluetooth headphones, Windows plays all sound in telephone
                quality while voice is on, and you are understood worse.
              </p>
              <button onClick={() => void save({ microphone: better }, true)}>Use {better}</button>
            </div>
          )}
          <Check on={status.at_start} onChange={(at_start) => void save({ at_start })} hint="The microphone is then on until you turn voice off.">
            Turn on voice when the app starts
          </Check>
          <Check
            on={!status.name_needed}
            onChange={(on) => void save({ name_needed: !on }, true)}
            hint="Everything you say while voice is on is then sent to ChatGPT or Claude, also when you talk to somebody else."
          >
            I do not want to say “{status.name}” first
          </Check>
          <h3>Her voice</h3>
          <label className="setting">
            Voice
            <select
              value={status.voice}
              onChange={(event) => {
                const voice = event.target.value
                void save({ voice })
                void play(voice, status.speeds[voice] ?? status.speed)
              }}
            >
              {status.voices.map(({ id, name, about }) => (
                <option key={id} value={id}>
                  {name} ({about})
                </option>
              ))}
            </select>
          </label>
          <label className="setting">
            Speed of this voice
            <select
              value={speed}
              onChange={(event) => {
                const speed = Number(event.target.value)
                void save({ speeds: { [status.voice]: speed } }) // the other voices keep theirs
                void play(status.voice, speed)
              }}
            >
              {SPEEDS.map(([speed, name]) => (
                <option key={speed} value={speed}>
                  {name}
                </option>
              ))}
              {!SPEEDS.some(([one]) => one === speed) && (
                <option value={speed}>{speed}</option>
              )}
            </select>
          </label>
          <div className="row">
            <button disabled={loading} onClick={() => void play(status.voice, speed)}>
              {loading ? 'Preparing…' : 'Play sample'}
            </button>
          </div>
          <Check on={status.read_answers} onChange={(read_answers) => void save({ read_answers }, true)} hint="Questions are always read.">
            Read answers aloud
          </Check>
          <Check on={status.read_prompts} onChange={(read_prompts) => void save({ read_prompts })}>
            Read a prompt for Claude Code aloud before I answer yes or no
          </Check>
          {error && <p role="alert">That did not work. Please try again.</p>}
          <Fold title="If she mishears you" about="Better hearing, your own words, corrections, and a microphone test.">
            {status.best_installed && (
              <Check
                on={status.best}
                onChange={(best) => void save({ best }, true)}
                hint="The most accurate model. It uses about 3.6 GB of memory, so turn it off for large games."
              >
                Best hearing
              </Check>
            )}
            {status.precise_installed && (
              <Check
                on={status.precise}
                onChange={(precise) => void save({ precise }, true)}
                hint="Fewer wrong words, above all in names. Takes up to 1.5 GB more memory and a little longer for each sentence."
              >
                Understand me more accurately
              </Check>
            )}
            <Words given={status.words} save={(words) => save({ words })} />
            <Corrections given={status.corrections} save={(corrections) => save({ corrections })} />
            <LearnedNames api={api} />
            <Compare
              api={api}
              session={session}
              recordings={status.recordings ?? false}
              mine={async () => status.microphone || (await standardMicrophone())}
              onUse={(microphone) => save({ microphone }, true)}
              onChange={() => void api.voiceStatus().then(setStatus, () => setError(true))}
            />
          </Fold>
          <Fold title="How she knows my voice" about="Teach it again, for example after choosing another microphone.">
            <p>
              Only your voice can allow something. This is a filter and not a lock: a recording or an imitation of your
              voice could pass it. After an answer you can go on without her name for a few seconds.
            </p>
            {on && state.learned ? (
              <div className="row">
                <button onClick={() => session.learn()}>Teach it my voice again</button>
                <button onClick={() => session.learn('name')}>Teach it how I say “{state.name}”</button>
                <button onClick={() => void session.forget()}>Forget my voice</button>
              </div>
            ) : (
              <p>{on ? 'She does not know your voice yet. Start above.' : 'Turn on voice above to change this.'}</p>
            )}
          </Fold>
        </>
      )}
      {error && !status && <p role="alert">That did not work. Please try again.</p>}
      {state.lesson && (
        <div className="actions">
          <button onClick={() => session.stopLearning()}>Cancel</button>
        </div>
      )}
    </>
  )
}

function Lesson(props: { lesson: NonNullable<VoiceState['lesson']>; name: string; hearing: boolean }) {
  const { lesson, name, hearing } = props
  if (lesson.of === 'name') {
    return (
      <div className="lesson">
        <p>Now say only my name, the way you always say it, {lesson.done + 1} of 3:</p>
        <blockquote>{name}</blockquote>
        <p aria-live="polite">{hearing ? 'Hearing you…' : (lesson.problem ?? 'Then wait a moment.')}</p>
      </div>
    )
  }
  const last = lesson.done >= TO_READ.length
  return (
    <div className="lesson">
      <p>
        {last ? 'One more, please:' : `Read this aloud, ${lesson.done + 1} of ${TO_READ.length}:`}
      </p>
      <blockquote>{TO_READ[lesson.done % TO_READ.length]}</blockquote>
      <p aria-live="polite">{hearing ? 'Hearing you…' : (lesson.problem ?? 'Then wait a moment.')}</p>
    </div>
  )
}

const MOST_WORDS = 40 // the same as in backend/app/config.py

/** Names and words that speech recognition should expect. */
function Words({ given, save }: { given: string[]; save: (words: string[]) => Promise<void> }) {
  const [word, setWord] = useState('')
  const add = async (event: FormEvent) => {
    event.preventDefault()
    const next = word.trim().replace(/\s+/g, ' ')
    setWord('')
    if (next && !given.some((w) => w.toLowerCase() === next.toLowerCase())) await save([...given, next])
  }
  return (
    <>
      <h3>Words I often say</h3>
      <p>
        Names and words that are easily misheard. They count from your next sentence. Your programs are
        known without this.
      </p>
      <ul className="word-list">
        {given.map((w) => (
          <li key={w}>
            {w}
            <button aria-label={`Remove “${w}”`} onClick={() => void save(given.filter((g) => g !== w))}>
              ×
            </button>
          </li>
        ))}
      </ul>
      <form className="row" onSubmit={(event) => void add(event)}>
        <input
          aria-label="New word"
          placeholder="For example a name"
          value={word}
          maxLength={40}
          pattern="[A-Za-z0-9][A-Za-z0-9 .'&+\-]+"
          title="Letters, numbers and spaces"
          onChange={(event) => setWord(event.target.value)}
        />
        <button disabled={word.trim().length < 2 || given.length >= MOST_WORDS}>Add</button>
      </form>
    </>
  )
}

const MOST_CORRECTIONS = 60

/** What speech recognition writes, and what the user really says. Luna adds to it as well. */
function Corrections(props: { given: Correction[]; save: (corrections: Correction[]) => Promise<void> }) {
  const { given, save } = props
  const [heard, setHeard] = useState('')
  const [meant, setMeant] = useState('')
  const plain = (text: string) => text.trim().replace(/\s+/g, ' ')
  const add = async (event: FormEvent) => {
    event.preventDefault()
    const next = { heard: plain(heard), meant: plain(meant) }
    setHeard('')
    setMeant('')
    await save([...given.filter((c) => c.heard.toLowerCase() !== next.heard.toLowerCase()), next])
  }
  return (
    <>
      <h3>Misheard words</h3>
      <p>
        If I keep hearing something wrong, write here what I hear and what you mean. I also add to this
        list when you tell me what you meant. Yes, no and stop are never changed.
      </p>
      <ul className="learned-names">
        {given.map((c) => (
          <li key={c.heard}>
            <span>
              “{c.heard}” means <b>{c.meant}</b>
            </span>
            <button aria-label={`Remove “${c.heard}”`} onClick={() => void save(given.filter((g) => g !== c))}>
              ×
            </button>
          </li>
        ))}
      </ul>
      <form className="row" onSubmit={(event) => void add(event)}>
        <input
          aria-label="What I hear"
          placeholder="What I hear"
          value={heard}
          maxLength={60}
          onChange={(event) => setHeard(event.target.value)}
        />
        <input
          aria-label="What you mean"
          placeholder="What you mean"
          value={meant}
          maxLength={60}
          onChange={(event) => setMeant(event.target.value)}
        />
        <button disabled={plain(heard).length < 2 || !plain(meant) || given.length >= MOST_CORRECTIONS}>Add</button>
      </form>
    </>
  )
}

/** What the user really meant when a program was misheard. */
function LearnedNames({ api }: { api: Api }) {
  const [names, setNames] = useState<HeardName[]>([])
  useEffect(() => {
    api.heardNames().then(setNames, () => setNames([]))
  }, [api])
  if (!names.length) return null
  const forget = (id: string) =>
    void api.forgetName(id).then(() => setNames((all) => all.filter((n) => n.id !== id)), () => undefined)
  return (
    <>
      <h3>Misheard programs</h3>
      <ul className="learned-names">
        {names.map((n) => (
          <li key={n.id}>
            <span>
              “{n.shown}” means <b>{n.meant}</b>
            </span>
            <button aria-label={`Forget “${n.shown}”`} onClick={() => forget(n.id)}>
              ×
            </button>
          </li>
        ))}
      </ul>
    </>
  )
}
