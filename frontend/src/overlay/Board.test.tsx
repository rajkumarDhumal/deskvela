import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Board, Source, Work } from '../board'
import { BoardView, STAYS_MS, type Spoken } from './Board'

const work: Work = {
  project: 'ai_ass', state: 'working', more: 0, percent: null, call: 'Edit liquid.ts → 2 added, 1 removed', asks: '', answer: null,
  topics: [{ name: 'Login page', state: 'done' }, { name: 'Settings panel', state: 'now' }, { name: 'Dark theme', state: 'queued' }],
  steps: [{ text: 'Read the design', state: 'done' }, { text: 'Edit the panel', state: 'now' }],
}
const board: Board = {
  work, place: null, full: false, sources: [], researching: false,
  answer: { id: 'a', from: 'My answer', text: 'It works now. Here is how.\n\n```ts\nconst a = 1\n```' },
}
const column = { left: 800, top: 48, width: 440, height: 900 }
const show = vi.fn()
const view = (change: Partial<Board> = {}, spoken: Spoken | null = null, at: typeof column | null = column) => (
  <BoardView board={{ ...board, ...change }} column={at} spoken={spoken} question={null} show={show} />
)

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('matchMedia', () => ({ matches: true }))
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

test('shows what is done, what is worked on and what waits', () => {
  render(view())
  expect(screen.getByText('✓ Login page · done')).toBeTruthy()
  expect(screen.getByText('Settings panel')).toBeTruthy()
  expect(screen.getByText('Dark theme · queued')).toBeTruthy()
  expect(screen.getByText('Edit liquid.ts → 2 added, 1 removed')).toBeTruthy()
  // No share of the work is made up.
  expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBeNull()
})

test('the big line can be opened to the whole answer', () => {
  const { rerender } = render(view())
  expect(screen.getByText('It works now.')).toBeTruthy()
  fireEvent.click(screen.getByText('Show it'))
  expect(show).toHaveBeenLastCalledWith(true)
  rerender(view({ full: true }))
  expect(screen.getByLabelText('The whole answer')).toBeTruthy()
  expect(screen.getByText('const a = 1')).toBeTruthy()
  expect(screen.queryByText('Settings panel')).toBeNull()
  fireEvent.click(screen.getByText('Close'))
  expect(show).toHaveBeenLastCalledWith(false)
})

test('the word she says is lit in the whole answer, and scrolling pauses that', () => {
  const { container } = render(view({ full: true }, { words: ['Here', 'is', 'how.'], at: 1 }))
  expect(container.querySelector('.now')?.textContent).toBe('is ')
  expect(container.querySelectorAll('.said')).toHaveLength(4)
  expect(screen.queryByText('Follow her voice')).toBeNull()
  fireEvent.wheel(container.querySelector('.text') as Element)
  fireEvent.click(screen.getByText('Follow her voice'))
  expect(screen.queryByText('Follow her voice')).toBeNull()
})

test('a question of Claude Code comes before the last answer', () => {
  render(view({ work: { ...work, state: 'waiting', asks: 'Should the panel be red or blue?' } }))
  expect(screen.getByText('Claude Code needs you')).toBeTruthy()
  expect(screen.getByText('Should the panel be red or blue?')).toBeTruthy()
})

const source = (id: string, read = true): Source => ({ id, title: `Page ${id}`, site: `${id}.org`, lines: ['one', 'two'], marked: [1], read })

test('a page opens when she reads it, and closes when the research is over', () => {
  const { rerender } = render(view({ sources: [source('a', false)], researching: true }))
  expect(screen.getByText('opening…')).toBeTruthy()
  rerender(view({ sources: [source('a')], researching: true }))
  act(() => vi.advanceTimersByTime(3 * STAYS_MS))
  expect(screen.getByText('found something')).toBeTruthy() // she may still use it
  // "at" is the style of what floats freely in her window: the line would lie over the first one.
  expect(screen.getByText('two').className).toBe('marked seen')
  rerender(view({ sources: [source('a')], researching: false }))
  act(() => vi.advanceTimersByTime(400))
  expect(screen.queryByText('Page a')).toBeNull()
})

test('a quickly read page can still be seen', () => {
  const { rerender } = render(view({ sources: [], researching: true }, null, null))
  rerender(view({ sources: [source('a')], researching: false }, null, null))
  act(() => vi.advanceTimersByTime(STAYS_MS - 600))
  expect(screen.getByText('Page a')).toBeTruthy()
  act(() => vi.advanceTimersByTime(1200))
  expect(screen.queryByText('Page a')).toBeNull()
})

test('at most four pages are open, and old ones do not come back', () => {
  render(view({ sources: ['a', 'b', 'c', 'd', 'e'].map((id) => source(id)), researching: true }))
  expect(screen.queryByText('Page a')).toBeNull()
  expect(screen.getByText('Page e')).toBeTruthy()
  cleanup()
  render(view({ sources: [source('a')], researching: false }))
  expect(screen.queryByText('Page a')).toBeNull()
})
