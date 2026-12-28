import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Api, OpenedEntry, Recalled } from './api'
import { Sign } from './overlay/Sign'
import { RecallPage } from './Recall'

const page: OpenedEntry = {
  id: 4, first: '2026-12-26T18:20:00Z', last: '2026-12-26T18:55:00Z', seconds: 1440, kind: 'page', app: 'Brave',
  title: 'Best microphones', site: 'rtings.com', address: 'https://rtings.com/microphones', whole: true,
}
const file: OpenedEntry = {
  ...page, id: 5, last: page.first, seconds: 20, kind: 'window', app: 'Code', title: 'a.py', site: '', address: '',
}
let state: Recalled
const api = {
  opened: vi.fn(async (words: string) => ({
    ...state, opened: state.opened.filter((entry) => entry.title.includes(words)),
  })),
  changeSettings: vi.fn(async ({ recall }: { recall: Partial<Recalled> }) => void (state = { ...state, ...recall })),
  pauseWatching: vi.fn(async () => {}),
  forgetWatched: vi.fn(async () => {}),
  deleteOpened: vi.fn(async (id: number) => void (state = { ...state, opened: state.opened.filter((one) => one.id !== id) })),
}
const show = () => render(<RecallPage api={api as unknown as Api} />)
beforeEach(() => {
  vi.clearAllMocks()
  state = { enabled: false, keep_days: 7, sign: null, opened: [page, file] }
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('it is off at first, and says plainly what is kept and sent', async () => {
  show()
  const box = await screen.findByRole<HTMLInputElement>('checkbox', { name: /^Perfect memory/ })
  expect(box.checked).toBe(false)
  const text = document.body.textContent
  expect(text).toContain('Nothing goes out with your messages')
  expect(text).toContain('what you type, passwords, password managers, private windows')
  expect(text).toContain('exclude under “Watch mode”')
  expect(screen.queryByText('Pause for 10 minutes')).toBeNull()
  fireEvent.click(box)
  expect(api.changeSettings).toHaveBeenCalledWith({ recall: { enabled: true } })
  await waitFor(() => expect(box.checked).toBe(true))
  fireEvent.change(screen.getByLabelText('Delete it after'), { target: { value: '14' } })
  expect(api.changeSettings).toHaveBeenLastCalledWith({ recall: { keep_days: 14 } })
})

test('searches, and deletes one entry', async () => {
  show()
  await screen.findByText(/a\.py/)
  fireEvent.change(screen.getByLabelText('Search what you had open'), { target: { value: 'micro' } })
  await waitFor(() => expect(screen.queryByText(/a\.py/)).toBeNull())
  expect(document.body.textContent).toContain('24 min')
  fireEvent.click(screen.getByLabelText('Delete: “Best microphones” on rtings.com'))
  expect(api.deleteOpened).toHaveBeenCalledWith(4)
  await screen.findByText('Nothing found')
})

test('forgets the last hour, and everything only after a question', async () => {
  const confirm = vi.fn(() => false)
  vi.stubGlobal('confirm', confirm)
  show()
  fireEvent.click(await screen.findByText('Forget the last hour'))
  expect(api.forgetWatched).toHaveBeenLastCalledWith(1)
  fireEvent.click(screen.getByText('Forget everything'))
  expect(api.forgetWatched).toHaveBeenCalledTimes(1)
  confirm.mockReturnValue(true)
  fireEvent.click(screen.getByText('Forget everything'))
  expect(api.forgetWatched).toHaveBeenLastCalledWith()
})

test('it can be paused here and at the sign', async () => {
  state = { ...state, enabled: true, sign: { state: 'on', until: null } }
  show()
  fireEvent.click(await screen.findByText('Pause for 10 minutes'))
  expect(api.pauseWatching).toHaveBeenCalledWith(10)
  render(<Sign watching={{ state: 'on', until: null, only_memory: true }} pause={() => {}} />)
  expect(screen.getByRole('status').textContent).toContain('Remembering')
})
