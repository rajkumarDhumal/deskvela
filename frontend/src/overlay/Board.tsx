import { invoke, isTauri } from '@tauri-apps/api/core'
import { useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import type { Board, Source, Work } from '../board'
import { begins, headline, parts, wordsOf } from './fulltext'
import './board.css'

/** What she says now, and which of its words. */
export interface Spoken { words: string[]; at: number }

const MARKS = { done: '✓', now: '◉', queued: '○', you: '!' }
const COPIED_MS = 1500

function copy(text: string): Promise<unknown> {
  // This window never has the keyboard, and a page without it may not write to the clipboard.
  return isTauri() ? invoke('copy_text', { text }) : navigator.clipboard.writeText(text)
}

export function Copy({ text }: { text: string }) {
  const [said, setSaid] = useState('')
  useEffect(() => {
    if (!said) return
    const timer = setTimeout(() => setSaid(''), COPIED_MS)
    return () => clearTimeout(timer)
  }, [said])
  return (
    <button className="copy" data-hit onClick={() => void copy(text).then(() => setSaid('Copied'), () => setSaid('Did not work'))}>
      {said || 'Copy'}
    </button>
  )
}

const WAVE = (height: number, shift: number) =>
  `M0 10 ${Array.from({ length: 81 }, (_, i) => `L${i * 10} ${(10 + height * Math.sin((i * Math.PI) / 10 + shift)).toFixed(1)}`).join(' ')}`

/** Flowing strands like Luna's own body. How far they reach is how much is done, if that is known. */
function Flow({ percent, moves }: { percent: number | null; moves: boolean }) {
  return (
    <div
      className={moves ? 'flow moves' : 'flow'}
      role="progressbar"
      aria-valuenow={percent ?? undefined}
      aria-label={percent === null ? 'Working' : undefined}
    >
      <div style={{ width: `${percent ?? 100}%` }}>
        <svg viewBox="0 0 800 20" preserveAspectRatio="none" aria-hidden="true">
          <path d={WAVE(6, 0)} />
          <path d={WAVE(4, 1.6)} />
          <path className="gold" d={WAVE(5, 3)} />
        </svg>
      </div>
    </div>
  )
}

function Progress({ work }: { work: Work }) {
  const at = work.topics.findIndex((topic) => topic.state === 'now')
  const now = at < 0 ? null : work.topics[at]
  const waiting = work.topics.filter((topic) => topic.state === 'queued')
  return (
    <section className="glass" aria-label={`Progress in ${work.project}`}>
      {work.topics.filter((topic) => topic.state === 'done').map((topic, i) => (
        <p className="finished" key={i}>
          ✓ {topic.name} · done
        </p>
      ))}
      {now && (
        <>
          <h1>
            {now.name}
            <span>{work.percent === null ? work.project : `${work.percent}%`}</span>
          </h1>
          <Flow percent={work.percent} moves={work.state === 'working'} />
          <ul>
            {work.steps.map((step, i) => (
              <li key={i} className={step.state}>
                <i aria-hidden="true">{MARKS[step.state]}</i>
                <span>
                  {step.text}
                  {step.state === 'now' && work.call && !work.call.includes(step.text) && <code>{work.call}</code>}
                </span>
              </li>
            ))}
          </ul>
        </>
      )}
      {waiting.map((topic, i) => (
        <p className="queued" key={i}>
          {topic.name} · queued
        </p>
      ))}
      {work.more > 0 && <p className="queued">{work.more} more queued</p>}
    </section>
  )
}

function Lit({ words, at }: { words: string[]; at: number }) {
  return words.map((word, i) => (
    <span key={i} className={i === at ? 'now' : i < at ? 'said' : undefined}>
      {word}{' '}
    </span>
  ))
}

/** The whole answer. It keeps the word she is saying about a third down, until the user scrolls. */
function Full(props: { text: string; from: string; spoken: Spoken | null; close: () => void }) {
  const { text, spoken } = props
  const shown = useMemo(() => parts(text), [text])
  const all = useMemo(() => wordsOf(shown), [shown])
  const box = useRef<HTMLDivElement>(null)
  const [follows, setFollows] = useState(true)
  const [said, setSaid] = useState(-1)
  const sentence = spoken?.words.join(' ') ?? ''
  const [start, setStart] = useState({ sentence: '', at: 0 })
  if (sentence && start.sentence !== sentence) {
    const found = begins(all, sentence.split(' '), Math.max(0, start.at))
    setStart({ sentence, at: found < 0 ? start.at : found })
  }
  const now = spoken && spoken.at >= 0 && start.sentence === sentence ? start.at + spoken.at : -1
  if (now >= 0 && now !== said) setSaid(now)
  useEffect(() => {
    const [holder, word] = [box.current, box.current?.querySelector<HTMLElement>('.now')]
    if (!follows || !holder || !word || now < 0) return
    const calm = matchMedia('(prefers-reduced-motion: reduce)').matches
    holder.scrollTo?.({ top: word.offsetTop - holder.clientHeight * 0.34, behavior: calm ? 'auto' : 'smooth' })
  }, [now, follows])
  return (
    <section className="glass full" data-hit aria-label="The whole answer">
      <header>
        <h2>{props.from}</h2>
        {!follows && <button onClick={() => setFollows(true)}>Follow her voice</button>}
        <Copy text={text} />
        <button onClick={props.close}>Close</button>
      </header>
      <div className="text" ref={box} onWheel={() => setFollows(false)} onPointerDown={() => setFollows(false)}>
        {shown.map((part, i) =>
          part.kind === 'code' ? (
            <figure key={i}>
              <figcaption>
                {part.language || 'code'}
                <Copy text={part.text} />
              </figcaption>
              <pre>{part.text}</pre>
            </figure>
          ) : (
            <p key={i} className={part.heading ? 'heading' : part.bullet ? 'bullet' : undefined}>
              <Lit words={part.words} at={said - part.from} />
            </p>
          ),
        )}
      </div>
    </section>
  )
}

export const STAYS_MS = 4200 // so that a page can be seen even if she was quick
const LINE_MS = 170
const [HIGH, ROW] = [168, 24] // of the part of the page that can be seen, and of a line
const MOST = 4

function Page({ source }: { source: Source }) {
  const [at, setAt] = useState(0)
  const last = source.lines.length - 1
  // At the end it goes back to what she was looking for.
  const seen = at >= last ? (source.marked[0] ?? at) : at
  useEffect(() => {
    if (at >= last) return
    const timer = setTimeout(() => setAt(at + 1), source.marked.includes(at) ? 4 * LINE_MS : LINE_MS)
    return () => clearTimeout(timer)
  }, [at, last, source.marked])
  return (
    <article className="glass page">
      <header>
        <b>{source.site || 'Website'}</b>
        <span>{!source.read ? 'opening…' : at < last ? 'reading…' : source.marked.length ? 'found something' : 'read'}</span>
      </header>
      <h2>{source.title}</h2>
      <div style={{ height: HIGH }}>
        <ol style={{ transform: `translateY(${-Math.max(0, seen * ROW - HIGH * 0.6)}px)` }}>
          {source.lines.map((line, i) => (
            <li key={i} className={`${source.marked.includes(i) && i <= at ? 'marked' : ''} ${i === seen ? 'seen' : ''}`}>
              {line}
            </li>
          ))}
        </ol>
      </div>
      <i style={{ width: `${source.read ? (100 * (at + 1)) / Math.max(1, last + 1) : 0}%` }} />
    </article>
  )
}

/** A window for each page she reads. It goes away when she is done with her research. */
function Sources({ sources, researching }: { sources: Source[]; researching: boolean }) {
  // What was read before this window was open is over.
  const [closed, setClosed] = useState(() => new Set(researching ? [] : sources.map(({ id }) => id)))
  const since = useRef(new Map<string, number>())
  const open = sources.filter(({ id }) => !closed.has(id))
  const key = open.map(({ id, read }) => `${id} ${read}`).join()
  useEffect(() => {
    const look = () => {
      const now = performance.now()
      const over = open.filter(({ id, read }, i) => {
        if (!read) return !researching
        const seen = since.current.get(id) ?? now
        since.current.set(id, seen)
        return now - seen >= STAYS_MS && (!researching || open.length - i > MOST)
      })
      if (over.length) setClosed((before) => new Set([...before, ...over.map(({ id }) => id)]))
    }
    look()
    if (!open.length) return
    const timer = setInterval(look, 300)
    return () => clearInterval(timer)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `key` stands for `open`, which is new each time
  }, [key, researching])
  return open.slice(-MOST).map((source) => <Page key={source.id} source={source} />)
}

interface Props {
  board: Board
  /** The column inside this window, or null if VS Code cannot be seen. */
  column: { left: number; top: number; width: number; height: number } | null
  spoken: Spoken | null
  question: ReactNode // instead of the answer, while she waits for a yes
  show: (full: boolean) => void
}

export function BoardView({ board, column, spoken, question, show }: Props) {
  const { work, answer, full, sources, researching } = board
  const asks = work?.state === 'waiting' ? work.asks : ''
  const pages = <Sources sources={sources} researching={researching} />
  // The pages lie left of the column, over the code.
  const left = column && column.left > 340 ? column.left - 332 : 12
  return (
    <>
      <div className="sources" style={{ left, top: column?.top ?? 48 }}>
        {pages}
      </div>
      {column && (
        <div className="column" style={column as CSSProperties}>
          {full && answer && !question ? (
            <Full key={answer.id} text={answer.text} from={answer.from} spoken={spoken} close={() => show(false)} />
          ) : (
            <>
              {work && work.state !== 'closed' && <Progress work={work} />}
              {question}
              {!question && (asks || answer) && (
                <section className={asks && !spoken ? 'glass answer you' : 'glass answer'}>
                  <h2>{asks && !spoken ? 'Claude Code needs you' : answer?.from}</h2>
                  <p>
                    {spoken ? <Lit words={spoken.words} at={spoken.at} /> : asks ? headline(asks) : answer && headline(answer.text)}
                  </p>
                  {answer && (!asks || spoken) && (
                    <button data-hit onClick={() => show(true)}>
                      Show it
                    </button>
                  )}
                </section>
              )}
            </>
          )}
        </div>
      )}
    </>
  )
}
