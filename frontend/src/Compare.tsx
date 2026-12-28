import { useEffect, useRef, useState } from 'react'
import type { Api, MicrophoneResult } from './api'
import { microphones, recordAll, type Recording } from './voice'
import type { VoiceSession } from './voiceSession'

interface Props {
  api: Api
  session: VoiceSession
  recordings: boolean // whether some of an earlier time are still there
  mine: () => Promise<string> // the name of the one that is in use
  onUse: (microphone: string) => Promise<void>
  onChange: () => void
}

type Step =
  | { at: 'start'; problem?: string }
  | { at: 'preparing' }
  | { at: 'reading'; sentences: string[]; number: number }
  | { at: 'working' }
  | { at: 'results'; found: MicrophoneResult[] }

/** The user reads some sentences once. All microphones record together, and the best one is offered. */
export function Compare({ api, session, recordings, mine, onUse, onChange }: Props) {
  const [step, setStep] = useState<Step>({ at: 'start' })
  const recording = useRef<Recording | null>(null)
  const sent = useRef<Promise<void>[]>([])
  const wasOn = useRef(false)
  const left = useRef(false)

  const end = () => {
    // Asking for the results also frees the memory of the speech models.
    if (recording.current && !wasOn.current) void api.comparison().catch(() => {})
    recording.current?.stop()
    recording.current = null
    if (wasOn.current) void session.start()
    wasOn.current = false
  }
  const endLater = useRef(end)
  useEffect(() => {
    endLater.current = end
  })
  useEffect(() => {
    left.current = false
    return () => {
      left.current = true // the page was left
      endLater.current()
    }
  }, [])

  const begin = async (all: boolean) => {
    setStep({ at: 'preparing' })
    wasOn.current = session.snapshot().phase !== 'off'
    session.stop()
    try {
      const { sentences } = await api.beginComparison()
      sent.current = []
      const found = await microphones()
      const used = all ? '' : await mine()
      const opened = await recordAll(all ? found : found.filter((one) => one.label === used))
      if (left.current) return opened.stop()
      recording.current = opened
      recording.current.take() // what was before the first sentence
      setStep({ at: 'reading', sentences, number: 0 })
    } catch {
      end()
      setStep({ at: 'start', problem: 'The microphone could not be opened. Is it connected, or in use by another program?' })
    }
  }
  const next = async (sentences: string[], number: number) => {
    // The next sentence is read meanwhile. A recording that is lost only makes the result less exact.
    for (const { microphone, sound } of recording.current?.take() ?? []) {
      sent.current.push(api.addToComparison(number, microphone, sound).catch(() => {}))
    }
    if (number + 1 < sentences.length) return setStep({ at: 'reading', sentences, number: number + 1 })
    recording.current?.stop()
    recording.current = null
    setStep({ at: 'working' })
    try {
      await Promise.all(sent.current)
      const found = await api.comparison()
      setStep(found.length ? { at: 'results', found } : { at: 'start', problem: 'Nothing was recorded.' })
    } catch {
      setStep({ at: 'start', problem: 'The recordings could not be compared. Please try again.' })
    }
    onChange()
    end()
  }
  const choose = async (microphone: string) => {
    try {
      await api.useComparison(microphone)
      await onUse(microphone)
      setStep({ at: 'start' })
    } catch {
      setStep({ at: 'start', problem: 'This microphone could not be chosen.' })
    }
  }

  return (
    <section aria-label="Practise with my voice">
      <h3>Practise with my voice</h3>
      {step.at === 'start' && (
        <>
          {step.problem && <p role="alert">{step.problem}</p>}
          <p>
            You read 30 short sentences once, the way you talk to her. She learns how your words come out of the speech
            recognition, and your voice. That takes about three minutes. The recordings stay on this laptop until you
            delete them.
          </p>
          <div className="row">
            <button className="primary" onClick={() => void begin(false)}>Practise</button>
            <button onClick={() => void begin(true)}>Compare all my microphones</button>
            {recordings && (
              <button onClick={() => void api.deleteComparison().then(onChange, onChange)}>Delete the recordings</button>
            )}
          </div>
        </>
      )}
      {step.at === 'preparing' && <p aria-live="polite">Getting ready…</p>}
      {step.at === 'reading' && (
        <div className="lesson">
          <p>
            Read this aloud, {step.number + 1} of {step.sentences.length}, then press Next:
          </p>
          <blockquote>{step.sentences[step.number]}</blockquote>
          <div className="row">
            <button className="primary" autoFocus key={step.number} onClick={() => void next(step.sentences, step.number)}>
              Next
            </button>
            <button onClick={() => { recording.current?.take(); setStep({ ...step }) }}>I misread it, start this one again</button>
            <button onClick={() => { end(); setStep({ at: 'start' }) }}>Cancel</button>
          </div>
        </div>
      )}
      {step.at === 'working' && <p aria-live="polite">Listening to the recordings. This can take a minute…</p>}
      {step.at === 'results' && (
        <>
          {step.found.map((one, i) => (
            <div key={one.microphone} className="compared">
              <p>
                <strong>{one.microphone}</strong>
                {i === 0 && step.found.length > 1 && ' (understood you best)'}
                <br />
                {one.understood} of {one.of} sentences right, {Math.round(one.wrong_words * 100)}% of the words wrong,{' '}
                {one.answers} of {one.answers_of} times “yes” understood.
                {one.quiet && ' It heard you only very quietly.'}
              </p>
              {one.misheard.length > 0 && (
                <details>
                  <summary>What it got wrong</summary>
                  <ul>
                    {one.misheard.map(({ wanted, heard }) => (
                      <li key={wanted}>
                        “{wanted}” was understood as “{heard || 'nothing'}”
                      </li>
                    ))}
                  </ul>
                </details>
              )}
              <button className={i === 0 ? 'primary' : undefined} disabled={!one.enough} onClick={() => void choose(one.microphone)}>
                {step.found.length > 1 ? 'Use this one' : 'Learn from this'}
              </button>
            </div>
          ))}
          <button onClick={() => setStep({ at: 'start' })}>Change nothing</button>
        </>
      )}
    </section>
  )
}
