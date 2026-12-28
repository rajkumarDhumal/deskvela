import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Api, SpeaksUp } from './api'
import type { SpeaksUpNotice } from './backend'
import { luna } from './luna'
import { SpeaksUpPage, useSpeaksUp } from './SpeaksUp'

let state: SpeaksUp
const api = {
  speaksUp: async () => state,
  changeSettings: vi.fn(async ({ speaks_up }: { speaks_up: Partial<SpeaksUp> }) => void (state = { ...state, ...speaks_up })),
  setTools: vi.fn(async ({ claude_code_news }: { claude_code_news: boolean }) => void (state = { ...state, claude_code: claude_code_news })),
  beQuiet: vi.fn(async (minutes: number) => void (state = { ...state, until: minutes ? '15:10' : null })),
  noticeTold: vi.fn(async () => {}),
}
const given = api as unknown as Api

beforeEach(() => {
  vi.clearAllMocks()
  state = {
    enabled: true, battery: true, plans: true, prompts: true, claude_code: true, quiet_hours: true,
    quiet_from: '23:00', quiet_to: '07:00', most_per_hour: 6, until: null, held: [], said: [],
  }
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

function Teller({ notice, wait, say }: { notice: SpeaksUpNotice | null; wait: boolean; say: (text: string) => void }) {
  useSpeaksUp(given, notice, wait, say)
  return null
}

test('a notice is shown and said once, and not while somebody talks', () => {
  const [say, moment] = [vi.fn(), vi.spyOn(luna, 'moment')]
  const notice: SpeaksUpNotice = { key: 'claude a 1', say: 'Claude Code is waiting for you in shop.', state: 'waiting' }
  const { rerender } = render(<Teller notice={notice} wait say={say} />)
  expect(say).not.toHaveBeenCalled()
  expect(api.noticeTold).not.toHaveBeenCalled() // so the backend keeps it
  rerender(<Teller notice={{ ...notice }} wait={false} say={say} />)
  expect(say).toHaveBeenCalledExactlyOnceWith(notice.say)
  expect(moment).toHaveBeenCalledExactlyOnceWith('unclear', notice.say)
  expect(api.noticeTold).toHaveBeenCalledExactlyOnceWith(notice.key)
  rerender(<Teller notice={null} wait={false} say={say} />) // the connection was lost for a moment
  rerender(<Teller notice={{ ...notice }} wait={false} say={say} />)
  expect(say).toHaveBeenCalledOnce()
  rerender(<Teller notice={{ key: 'battery 20', say: 'The battery is at 20 percent.', state: 'waiting' }} wait={false} say={say} />)
  expect(say).toHaveBeenCalledTimes(2)
})

test('one that was held back and is over by then is never told', () => {
  const say = vi.fn()
  const { rerender } = render(<Teller notice={{ key: 'a', say: 'Old.', state: 'done' }} wait say={say} />)
  rerender(<Teller notice={null} wait say={say} />)
  rerender(<Teller notice={null} wait={false} say={say} />)
  expect(say).not.toHaveBeenCalled()
})

test('everything can be switched on one page', async () => {
  render(<SpeaksUpPage api={given} />)
  fireEvent.click(await screen.findByRole('checkbox', { name: /^Battery low/ }))
  expect(api.changeSettings).toHaveBeenLastCalledWith({ speaks_up: { battery: false } })
  fireEvent.click(screen.getByRole('checkbox', { name: /^Claude Code/ }))
  expect(api.setTools).toHaveBeenCalledWith({ claude_code_news: false }) // the setting that was there before
  fireEvent.change(screen.getByLabelText('Until'), { target: { value: '08:30' } })
  expect(api.changeSettings).toHaveBeenLastCalledWith({ speaks_up: { quiet_to: '08:30' } })
  fireEvent.change(screen.getByLabelText('At most in one hour'), { target: { value: '3' } })
  expect(api.changeSettings).toHaveBeenLastCalledWith({ speaks_up: { most_per_hour: 3 } })
  fireEvent.click(screen.getByRole('checkbox', { name: /^She speaks up first/ }))
  expect(api.changeSettings).toHaveBeenLastCalledWith({ speaks_up: { enabled: false } })
  await waitFor(() => expect(screen.getByRole<HTMLInputElement>('checkbox', { name: /^Battery low/ }).disabled).toBe(true))
})

test('quiet for an hour, and what was told and what was not', async () => {
  state.held = ['The battery is at 20 percent.']
  state.said = [{ at: '2027-01-07T12:00:00+05:30', say: 'Claude Code is finished in shop.' }]
  render(<SpeaksUpPage api={given} />)
  fireEvent.click(await screen.findByText('Be quiet for an hour'))
  expect(api.beQuiet).toHaveBeenCalledWith(60)
  fireEvent.click(await screen.findByText('Speak up again (quiet until 15:10)'))
  expect(api.beQuiet).toHaveBeenLastCalledWith(0)
  screen.getByText('The battery is at 20 percent.')
  screen.getByText('Claude Code is finished in shop.')
})
