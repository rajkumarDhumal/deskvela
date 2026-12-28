import type { Action, Message, Task } from './api'
import type { Area } from './luna'

/** How Claude Code is going in VS Code, from app/developer.py. */
export interface Work {
  project: string
  state: 'working' | 'waiting' | 'resting' | 'closed'
  topics: { name: string; state: 'done' | 'now' | 'queued' }[]
  more: number // prompts that wait and are not listed
  percent: number | null // unknown unless Claude Code keeps a list of steps
  steps: { text: string; state: 'done' | 'now' | 'queued' | 'you' }[]
  call: string
  asks: string
  answer: Answer | null // once it is finished
}
export interface Answer { id: string; text: string }
export interface Developer { work: Work | null; place: { area: Area; covered: boolean } | null }

/** A website she reads, for its pop-up. */
export interface Source {
  id: string
  title: string
  site: string
  lines: string[]
  marked: number[] // the lines about the question
  read: boolean // she has it
}

/** What Developer mode shows in Luna's own window. */
export interface Board extends Developer {
  answer: (Answer & { from: 'My answer' | 'Claude Code' }) | null // the newest
  full: boolean // all of it instead of its beginning
  sources: Source[]
  researching: boolean
}

const RESEARCH = 'read_together'
const READS = new Set(['open_page', 'read_page', RESEARCH])

/** Developer mode shows each page. Without it, only research has pop-ups. */
export const sourcesOf = (steps: Action[], every: boolean): Source[] =>
  steps
    .filter((step) => (every ? READS.has(step.tool ?? '') : step.tool === RESEARCH) && (step.pages || step.state === 'running'))
    .flatMap(({ id, summary, state, pages }) =>
      pages
        ? pages.map((page, i) => ({ id: pages.length > 1 ? `${id} ${i}` : id, ...page, read: page.read || state !== 'running' }))
        : [{ id, title: summary, site: '', lines: [], marked: [], read: false }],
    )

/** The last answer that is more than a word about a step. */
export function replyOf(messages: Message[]): Answer | null {
  const reply = messages.findLast((m) => m.role === 'assistant' && m.content.trim())
  return reply ? { id: reply.id, text: reply.content } : null
}

/** Luna's own plan of a longer job, shown like the work of Claude Code. */
export function workOf(task: Task): Work {
  const states = { todo: 'queued', doing: 'now', done: 'done', failed: 'you', skipped: 'done' } as const
  const done = task.steps.filter((step) => step.state === 'done' || step.state === 'skipped').length
  const from = Math.max(0, Math.min(done - 1, task.steps.length - 4))
  return {
    project: 'My plan', state: 'working', more: 0, call: '', asks: '', answer: null,
    topics: [{ name: task.goal, state: 'now' }],
    percent: Math.round((100 * done) / Math.max(1, task.steps.length)),
    steps: task.steps.slice(from, from + 4).map((step) => ({ text: step.text, state: states[step.state] })),
  }
}

const POLITE = '(?:(?:ok|okay|hey)[, ]+)?(?:(?:luna|deskvela)[, ]+)?(?:(?:can|could) you )?(?:please )?'
const WHAT = '(?:it|that|this|the (?:full |whole |complete )?(?:answer|response|text|panel)|(?:everything|all of it))'
const SHOW = new RegExp(`^${POLITE}show(?: me)? ${WHAT}(?:,? please)?[.!?]*$`, 'i')
const CLOSE = new RegExp(`^${POLITE}(?:close|hide|minimi[sz]e) ${WHAT}(?:,? please)?[.!?]*$`, 'i')

/** "Show it" and "close it" are for the app itself, so they work at once and cost nothing. */
export const boardWish = (text: string) => (SHOW.test(text.trim()) ? 'show' : CLOSE.test(text.trim()) ? 'close' : null)
