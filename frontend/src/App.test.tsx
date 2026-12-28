import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { App } from './App'

class FakeSocket {
  static all: FakeSocket[] = []
  sent: string[] = []
  onopen?: () => void
  onmessage?: (event: { data: string }) => void
  onclose?: () => void
  constructor(public url: string) {
    FakeSocket.all.push(this)
  }
  send(data: string) {
    this.sent.push(data)
  }
  close() {}
}
const connection = () => screen.getByText(/^Backend /).textContent
const latest = () => FakeSocket.all.at(-1) as FakeSocket
const emit = (event: object) => act(() => latest().onmessage?.({ data: JSON.stringify(event) }))
const metrics = {
  type: 'metrics', cpu_percent: 12.4, ram_used_mb: 10240, ram_total_mb: 24576,
  gpu: { percent: 7, vram_used_mb: 1536, vram_total_mb: 4096 },
  local: { state: 'unloaded', allow_loading: true, model: 'test-model', size_mb: null, vram_mb: null },
  cloud: {
    enabled: false, mode: 'local', model: 'opus', effort: 'auto', confirm: 'when_needed', opus_for_hard: true, installed: true, allowance: null,
  },
  chatgpt: {
    enabled: false, model: 'gpt-6-luna', effort: 'medium', confirm: 'when_needed', delegate: true, installed: true, allowance: null,
    also_sent: ['your ChatGPT account', 'your own instructions for Codex (AGENTS.md)'],
  },
}

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function () { this.open = true }
  FakeSocket.all = []
  vi.stubGlobal('WebSocket', FakeSocket)
  vi.stubGlobal('fetch', vi.fn(async (url: string) =>
    Response.json(url.endsWith('/cloud') ? { this_month: {} } : [])))
  vi.stubEnv('VITE_BACKEND_URL', 'http://127.0.0.1:9')
  vi.stubEnv('VITE_BACKEND_TOKEN', 'abc')
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
})

test('authenticates in the first message, never in the URL, and shows live metrics', () => {
  render(<App />)
  act(() => latest().onopen?.())
  expect(latest().url).toBe('ws://127.0.0.1:9/events')
  expect(latest().sent).toEqual(['{"token":"abc"}'])
  expect(connection()).toBe('Backend not connected')
  emit({ type: 'ready' })
  emit(metrics)
  expect(connection()).toBe('Backend connected')
  expect(screen.getByText('VRAM 1.5 / 4.0 GB')).toBeTruthy()
})

test('clears stale metrics when the connection drops, then reconnects', () => {
  vi.useFakeTimers()
  render(<App />)
  emit({ type: 'ready' })
  emit(metrics)
  const before = FakeSocket.all.length
  act(() => latest().onclose?.())
  expect(screen.queryByText(/VRAM/)).toBeNull()
  expect(connection()).toBe('Backend not connected')
  act(() => vi.advanceTimersByTime(2000))
  expect(FakeSocket.all.length).toBe(before + 1)
})

test('no local model is offered', async () => {
  render(<App />)
  emit({ type: 'ready' })
  emit(metrics)
  const options = [...screen.getByLabelText<HTMLSelectElement>(/Answered by/).options].map((o) => o.text)
  expect(options).toEqual(['ChatGPT', 'Claude', 'Nobody (off)'])
  expect(document.body.textContent).not.toMatch(/local|test-model/i)
  emit({ ...metrics, cloud: { ...metrics.cloud, mode: 'auto' } }) // from an older version
  expect(screen.getByLabelText<HTMLSelectElement>(/Answered by/).value).toBe('local')
})

const patches = () => vi.mocked(fetch).mock.calls
  .filter(([, init]) => init?.method === 'PATCH').map(([, init]) => JSON.parse(String(init?.body)))
const chooseMode = (value: string) =>
  fireEvent.change(screen.getByLabelText(/Answered by/), { target: { value } })

test('Claude is only turned on after the explanation is accepted', async () => {
  render(<App />)
  emit(metrics)
  chooseMode('cloud')
  expect(screen.getByRole('dialog').textContent).toContain('email address')
  fireEvent.click(screen.getByText('Cancel'))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(patches()).toEqual([])
  chooseMode('cloud')
  fireEvent.click(screen.getByText('Turn on Claude'))
  await waitFor(() =>
    expect(patches()).toEqual([{ routing: { mode: 'cloud' }, cloud: { enabled: true } }]))
})

test('shows the plan use, and turning it off needs no confirmation', async () => {
  render(<App />)
  const allowance = { five_hour: { used_percent: 13, resets_at: 1 }, seven_day: { used_percent: 2, resets_at: 1 } }
  emit({ ...metrics, cloud: { ...metrics.cloud, enabled: true, mode: 'cloud', allowance } })
  expect(screen.getByText(/Claude plan: 13% of 5 hours, 2% of week used/)).toBeTruthy()
  expect(screen.getByText('Send to Claude')).toBeTruthy()
  chooseMode('local')
  await waitFor(() => expect(patches()).toEqual([{ routing: { mode: 'local' } }]))
})

test('harder requests can stay with the chosen model', async () => {
  render(<App />)
  const claude = { ...metrics.cloud, enabled: true, mode: 'cloud' }
  emit({ ...metrics, cloud: claude })
  expect(screen.queryByLabelText('Opus for harder requests')).toBeNull() // it is Opus already
  emit({ ...metrics, cloud: { ...claude, model: 'sonnet' } })
  fireEvent.click(screen.getByLabelText('Opus for harder requests'))
  await waitFor(() => expect(patches()).toEqual([{ cloud: { opus_for_hard: false } }]))
})

test('turning on ChatGPT includes Claude only if the user leaves that ticked', async () => {
  render(<App />)
  emit(metrics)
  chooseMode('chatgpt')
  const text = screen.getByRole('dialog').textContent
  for (const part of ['OpenAI', 'Anthropic', 'without asking again']) expect(text).toContain(part)
  fireEvent.click(screen.getByText('Turn on ChatGPT and Claude'))
  chooseMode('chatgpt')
  fireEvent.click(screen.getByLabelText(/Let ChatGPT hand hard tasks/))
  expect(screen.getByRole('dialog').textContent).not.toContain('Anthropic')
  fireEvent.click(screen.getByText('Turn on ChatGPT'))
  await waitFor(() => expect(patches()).toEqual([
    { routing: { mode: 'chatgpt' }, chatgpt: { enabled: true, delegate: true }, cloud: { enabled: true } },
    { routing: { mode: 'chatgpt' }, chatgpt: { enabled: true, delegate: false } },
  ]))
})

test('in ChatGPT mode, the handover to Claude can be switched, with consent if Claude is off', async () => {
  render(<App />)
  const chatgpt = { ...metrics.chatgpt, enabled: true, allowance: { thirty_day: { used_percent: 4, resets_at: 1 } } }
  emit({ ...metrics, cloud: { ...metrics.cloud, mode: 'chatgpt' }, chatgpt })
  expect(screen.getByText('ChatGPT plan: 4% of month used')).toBeTruthy()
  const box = () => screen.getByLabelText<HTMLInputElement>('Hands hard tasks to Claude')
  expect(box().checked).toBe(false)
  fireEvent.click(box())
  expect(screen.getByRole('dialog').textContent).toContain('Anthropic')
  fireEvent.click(screen.getByText('Cancel'))
  emit({ ...metrics, cloud: { ...metrics.cloud, mode: 'chatgpt', enabled: true }, chatgpt })
  expect(box().checked).toBe(true)
  expect(screen.getByText(/ChatGPT plan: .* · Claude plan: /)).toBeTruthy()
  fireEvent.click(box())
  await waitFor(() => expect(patches()).toEqual([{ chatgpt: { delegate: false } }]))
})

test('explains what to do when there is no backend', () => {
  vi.stubEnv('VITE_BACKEND_URL', undefined)
  render(<App />)
  expect(screen.getByRole('alert').textContent).toContain('Open the desktop app')
  expect(FakeSocket.all).toHaveLength(0)
})

test('what she tells by herself is confirmed once, so that it does not come again', async () => {
  render(<App />)
  emit({ type: 'ready' })
  const speaks_up = { key: 'battery 20', say: 'The battery is at 20 percent.', state: 'waiting' }
  emit({ ...metrics, speaks_up })
  emit({ ...metrics, speaks_up: { ...speaks_up, say: 'The battery is at 19 percent.' } })
  const told = () => vi.mocked(fetch).mock.calls.filter(([url]) => String(url).endsWith('/speaks-up/told'))
  await waitFor(() => expect(told()).toHaveLength(1))
  expect(JSON.parse(String(told()[0]?.[1]?.body))).toEqual({ key: 'battery 20' })
})
