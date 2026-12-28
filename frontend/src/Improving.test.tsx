import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { Api, SentPrompt } from './api'
import { ImprovingLine, sentAlone, SelfImprovement } from './Improving'
import { Toast, TOAST_MS } from './overlay/Toast'

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

const sent: SentPrompt[] = [
  { id: '1', sent_at: '2026-12-26T18:00:00.000+00:00', kind: 'build', prompt: 'Make the text wider.', replaced: 'my draft', state: 'arrived' },
]

function fake(on: boolean) {
  const changes: object[] = []
  const api = {
    sentPrompts: async () => sent,
    toolStatus: async () => ({ self_improvement: on }),
    setTools: async (change: { self_improvement: boolean }) => {
      changes.push(change)
      on = change.self_improvement
    },
  } as unknown as Api
  return { api, changes }
}

test('only a prompt that really went out by itself is shown', () => {
  const step = { tool: 'tell_claude_code', state: 'done', summary: 'Self-improvement: ask Claude Code to fix the clock' }
  expect(sentAlone(step)).toBe('Self-improvement: asked Claude Code to fix the clock')
  expect(sentAlone({ ...step, state: 'running' })).toBeNull()
  expect(sentAlone({ ...step, state: 'failed' })).toBeNull()
  expect(sentAlone({ ...step, summary: 'Send this to Claude Code in Visual Studio Code' })).toBeNull()
  expect(sentAlone({ ...step, tool: 'click' })).toBeNull()
})

test('the switch says what still asks, and the log can be read', async () => {
  const changed: boolean[] = []
  render(<SelfImprovement api={fake(false).api} on={false} disabled={false} onChange={(on) => changed.push(on)} />)
  fireEvent.click(screen.getByRole('checkbox'))
  expect(changed).toEqual([true])
  expect((await screen.findByText(/Prompts she sent by herself/)).textContent).toContain('(1)')
  expect(screen.getByText(/Make the text wider\./).textContent).toContain('replaced what was in the prompt: “my draft”')
  expect(screen.getByText(/still asks before restarting/)).toBeTruthy()
})

test('while it is on, one click in the chat window turns it off', async () => {
  const { api, changes } = fake(true)
  render(<ImprovingLine api={api} />)
  fireEvent.click(await screen.findByText('Turn off'))
  await waitFor(() => expect(screen.queryByText(/mode is on/)).toBeNull())
  expect(changes).toEqual([{ self_improvement: false }])
})

test('nothing is in the way while it is off', async () => {
  render(<ImprovingLine api={fake(false).api} />)
  await act(async () => {})
  expect(document.body.textContent).toBe('')
})

test('the pop-up goes away by itself and has nothing to click', () => {
  vi.useFakeTimers()
  const { rerender } = render(<Toast toast={null} />)
  rerender(<Toast toast={{ id: 1, text: 'Self-improvement: asked Claude Code to fix X' }} />)
  expect(screen.getByText('Self-improvement').tagName).toBe('STRONG')
  expect(screen.getByText('asked Claude Code to fix X')).toBeTruthy()
  expect(screen.queryByRole('button')).toBeNull()
  act(() => vi.advanceTimersByTime(TOAST_MS - 1000))
  rerender(<Toast toast={{ id: 2, text: 'The next one' }} />)
  act(() => vi.advanceTimersByTime(TOAST_MS - 1000))
  expect(screen.getByText('The next one')).toBeTruthy()
  act(() => vi.advanceTimersByTime(1000))
  expect(screen.getByRole('status').textContent).toBe('')
})

test('the pop-up does not stay when the main window starts again', () => {
  const { rerender } = render(<Toast toast={null} />)
  rerender(<Toast toast={{ id: 1, text: 'Self-improvement: asked X' }} />)
  rerender(<Toast toast={null} />)
  expect(screen.getByRole('status').textContent).toBe('')
})

test('an old message does not come back when a window opens', () => {
  render(<Toast toast={{ id: 5, text: 'Old' }} />)
  expect(screen.queryByText('Old')).toBeNull()
})
