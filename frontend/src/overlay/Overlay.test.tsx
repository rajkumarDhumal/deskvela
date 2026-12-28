import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { START, type Command, type LunaState } from '../luna'
import { Figure } from './figure'
import { Overlay } from './Overlay'

/** Joins both ends at once, so that a test does not have to wait. */
class FakeChannel {
  static sent: Command[] = []
  static page: FakeChannel | null = null
  onmessage: ((event: { data: unknown }) => void) | null = null
  constructor() {
    FakeChannel.page = this
  }
  postMessage(command: Command) {
    FakeChannel.sent.push(command)
  }
  close() {}
}
const tell = (change: Partial<LunaState>) =>
  act(() => {
    const state = { ...START, backend: 'ready', voice: 'on', learned: true, ...change }
    FakeChannel.page?.onmessage?.({ data: { type: 'state', state } })
  })

beforeEach(() => {
  vi.useFakeTimers()
  FakeChannel.sent = []
  vi.stubGlobal('BroadcastChannel', FakeChannel)
  vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} }))
  HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext
  render(<Overlay />)
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

const ask = { id: 'x', title: 'Delete old.txt?', detail: '', yes: 'Yes, delete', aloud: true }

test('asks for the state when it opens', () => expect(FakeChannel.sent).toEqual([{ type: 'hello' }]))

test('answers a question, but not with a click that was on its way before', () => {
  tell({ ask, phase: 'approval' })
  const yes = screen.getByText('Yes, delete')
  fireEvent.click(yes)
  expect(FakeChannel.sent).toHaveLength(1)
  act(() => vi.advanceTimersByTime(700))
  fireEvent.click(yes)
  expect(FakeChannel.sent.at(-1)).toEqual({ type: 'answer', id: 'x', yes: true })
})

test('no is accepted at once', () => {
  tell({ ask, phase: 'approval' })
  fireEvent.click(screen.getByText('No'))
  expect(FakeChannel.sent.at(-1)).toEqual({ type: 'answer', id: 'x', yes: false })
})

test('work can be stopped from her bubble', () => {
  tell({ phase: 'tool', step: { id: 'a', tool: 'click', summary: 'Click “Send”', state: 'running' } })
  expect(screen.getByText('Click “Send”')).toBeTruthy()
  fireEvent.click(screen.getByText('Stop'))
  expect(FakeChannel.sent.at(-1)).toEqual({ type: 'stop' })
})

test('a click on her shows how much is used, and marks what is nearly full', () => {
  const usage = { chatgpt: 42, claude: 85, cpu: 30, ram: 60, vram: 50, disk: 70, down: 24, up: 3 }
  tell({ usage })
  expect(document.querySelector('.notch')?.textContent).toBe('Claude')
  fireEvent.click(screen.getByLabelText(/Show or hide usage/))
  expect(screen.getByText('↓24 ↑3', { exact: false })).toBeTruthy()
  expect(document.querySelector('.hot')?.textContent).toContain('85%')
  fireEvent.click(screen.getByText('Mic off'))
  expect(FakeChannel.sent.at(-1)).toEqual({ type: 'voice' })
})

test('she is still drawn on the same picture after a game or after she was hidden', () => {
  const canvas = document.querySelector('canvas')
  tell({ hidden: true })
  tell({ hidden: false })
  expect(document.querySelector('canvas')).toBe(canvas)
})

test('the look can change while she is there', () => {
  expect(document.documentElement.dataset.look).toBe('wave')
  tell({ look: 'face' })
  expect(document.documentElement.dataset.look).toBe('face')
  expect(screen.getByLabelText<HTMLElement>(/Show or hide usage/).style.width).toBe('99px')
  expect(screen.getByText('Mic on')).toBeTruthy()
  tell({ look: 'face', voice: 'off' })
  expect(screen.getByText('Mic off')).toBeTruthy()
  tell({ look: 'wave' })
  expect(screen.getByLabelText<HTMLElement>(/Show or hide usage/).style.width).toBe('264px')
  expect(screen.queryByText('Mic on')).toBeNull()
})

test('she closes her eyes while she stays in her place with nothing to do, and opens them for you', () => {
  const show = vi.spyOn(Figure.prototype, 'show')
  const dozes = () => show.mock.lastCall?.[0].dozes
  tell({ roams: false, look: 'face' })
  expect(dozes()).toBe(true)
  tell({ roams: false, look: 'face', voice: 'off' })
  expect(dozes()).toBe(true)
  tell({ roams: false, look: 'face', phase: 'thinking' })
  expect(dozes()).toBe(false)
  tell({ roams: true, look: 'face' })
  expect(dozes()).toBe(false)
  show.mockRestore()
})

test('a question is one line, and the rest comes after a click', () => {
  tell({ ask: { ...ask, title: 'Run a command to keep the screen on?', detail: 'This changes Windows settings.', more: 'powercfg /x' }, phase: 'approval' })
  expect(screen.getByText('This changes Windows settings.')).toBeTruthy()
  expect(screen.queryByText('powercfg /x')).toBeNull()
  fireEvent.click(screen.getByText('Details'))
  expect(screen.getByText('powercfg /x')).toBeTruthy()
})

test('a long prompt shows its beginning, and all of it after a click', () => {
  const detail = `${'word '.repeat(100)}end`
  tell({ ask: { ...ask, detail, readable: true }, phase: 'approval' })
  expect(screen.queryByText(/end$/)).toBeNull()
  fireEvent.click(screen.getByText('Show all'))
  expect(screen.getByText(/end$/)).toBeTruthy()
})
