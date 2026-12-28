import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Api, Learned, Watched } from './api'
import { luna } from './luna'
import { Sign } from './overlay/Sign'
import { LearnedPage, WatchPage } from './Watch'

const shell = vi.hoisted(() => ({ showLuna: vi.fn() }))
vi.mock('./backend', () => shell)

let watched: Watched
let learned: Learned
const api = {
  watched: async () => watched,
  learned: async () => learned,
  changeSettings: vi.fn(async ({ watch }: { watch: Partial<Watched> }) => void (watched = { ...watched, ...watch })),
  pauseWatching: vi.fn(async () => {}),
  forgetWatched: vi.fn(async () => {}),
  changeLearned: vi.fn(async () => {}),
  deleteLearned: vi.fn(async () => {}),
  deleteLesson: vi.fn(async () => {}),
  deleteShown: vi.fn(async () => {}),
}
beforeEach(() => {
  vi.clearAllMocks()
  watched = {
    enabled: false, keep_days: 7, excluded_apps: ['Spotify'], excluded_sites: [], review: true, state: 'off', sign: null,
    seen: [{ id: 1, at: '2026-12-27T09:00:00Z', text: 'Code “a.py”' }],
  }
  learned = {
    lessons: [{ id: 5, said: 'the crown', meant: 'the prompt' }],
    learned: [
      { id: 1, kind: 'habit', text: 'They start with VS Code', prompt: '', state: 'waiting' },
      { id: 2, kind: 'missing', text: 'Read PDFs', prompt: 'Add a tool', state: 'waiting' },
    ],
    scores: [{ begins: '2026-12-20', messages: 50, corrected: 4, repeated: 2, asked_again: 1, failed: 9, first_time: 86 }],
    tasks: [{ id: 9, name: 'export the report', text: '1. Go to Word' }],
    reviewed_at: null,
  }
})
afterEach(cleanup)

test('watch mode is off until the user turns it on, and says plainly what is sent', async () => {
  render(<WatchPage api={api as unknown as Api} />)
  const box = await screen.findByRole<HTMLInputElement>('checkbox', { name: /^Watch mode/ })
  expect(box.checked).toBe(false)
  expect(document.body.textContent).toContain('go to ChatGPT or Claude with each message')
  expect(document.body.textContent).toContain('what you type, passwords')
  fireEvent.click(box)
  expect(api.changeSettings).toHaveBeenCalledWith({ watch: { enabled: true } })
})

test('programs and sites can be excluded, and what was seen forgotten', async () => {
  render(<WatchPage api={api as unknown as Api} />)
  fireEvent.change(await screen.findByLabelText('Websites she never watches'), { target: { value: 'mybank.in' } })
  fireEvent.click(screen.getAllByText('Add')[1] as HTMLElement)
  expect(api.changeSettings).toHaveBeenCalledWith({ watch: { excluded_sites: ['mybank.in'] } })
  fireEvent.click(await screen.findByLabelText('Remove Spotify'))
  expect(api.changeSettings).toHaveBeenLastCalledWith({ watch: { excluded_apps: [] } })
  fireEvent.click(screen.getByText('Forget the last hour'))
  expect(api.forgetWatched).toHaveBeenCalledWith(1)
})

test('everything she learned can be read, changed and deleted', async () => {
  vi.stubGlobal('confirm', () => true)
  render(<LearnedPage api={api as unknown as Api} />)
  expect(await screen.findByText('86% of 50')).toBeTruthy()
  fireEvent.click(screen.getByLabelText('Change: the crown'))
  fireEvent.change(screen.getByLabelText('What you meant'), { target: { value: 'the new prompt' } })
  fireEvent.click(screen.getByText('Save'))
  await waitFor(() => expect(api.changeLearned).toHaveBeenCalledWith('lessons', 5, 'the new prompt', undefined))
  fireEvent.click(screen.getByLabelText('Delete: They start with VS Code'))
  expect(api.deleteLearned).toHaveBeenCalledWith(1)
  fireEvent.click(screen.getByLabelText('Delete: the crown'))
  expect(api.deleteLesson).toHaveBeenCalledWith(5)
  fireEvent.click(screen.getByLabelText('Delete: export the report'))
  expect(api.deleteShown).toHaveBeenCalledWith(9)
  fireEvent.click(screen.getByText('Delete all lessons and habits'))
  expect(api.deleteLearned).toHaveBeenLastCalledWith()
  vi.unstubAllGlobals()
})

test('the sign stays in sight while she watches, also if she is hidden', () => {
  luna.show({ hidden: true })
  expect(shell.showLuna).toHaveBeenLastCalledWith(false)
  luna.show({ watching: { state: 'on', until: null } })
  expect(shell.showLuna).toHaveBeenLastCalledWith(true)
  luna.show({ watching: null })
  expect(shell.showLuna).toHaveBeenLastCalledWith(false)
})

test('the sign pauses and goes on', () => {
  const pause = vi.fn()
  const { rerender } = render(<Sign watching={{ state: 'on', until: null }} pause={pause} />)
  fireEvent.click(screen.getByText('Pause 10 min'))
  expect(pause).toHaveBeenLastCalledWith(true)
  rerender(<Sign watching={{ state: 'paused', until: '14:20' }} pause={pause} />)
  expect(screen.getByRole('status').textContent).toContain('Paused until 14:20')
  fireEvent.click(screen.getByText('Go on'))
  expect(pause).toHaveBeenLastCalledWith(false)
  rerender(<Sign watching={{ state: 'showing', until: null }} pause={pause} />)
  fireEvent.click(screen.getByText('Cancel'))
  expect(pause).toHaveBeenLastCalledWith(true)
})
