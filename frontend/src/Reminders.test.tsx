import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { Api, type Reminder } from './api'
import { DueReminders, MorningCard, RemindersDialog, useReminders } from './Reminders'

const chime = vi.hoisted(() => vi.fn())
vi.mock('./voice', () => ({ chime }))

const tea: Reminder = {
  id: 3, key: '3 a', text: 'Tea', when: 'today at 18:00', due: true, put_off: null, say: 'Reminder: Tea',
}

beforeEach(() => {
  chime.mockClear()
  HTMLDialogElement.prototype.showModal ??= function () { this.open = true }
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})

function Told({ due, tell }: { due?: Reminder[]; tell: (text: string) => void }) {
  useReminders(due, tell)
  return null
}

test('tells each one once, and sounds again while nobody closes it', () => {
  vi.useFakeTimers()
  const tell = vi.fn()
  const { rerender } = render(<Told due={[tea]} tell={tell} />)
  rerender(<Told due={[{ ...tea, say: 'Reminder from yesterday: Tea' }]} tell={tell} />)
  expect(tell.mock.calls).toEqual([['Reminder: Tea']])
  expect(chime).toHaveBeenCalledTimes(1)
  vi.advanceTimersByTime(61_000)
  expect(chime).toHaveBeenCalledTimes(2)

  rerender(<Told due={[]} tell={tell} />)
  vi.advanceTimersByTime(600_000)
  expect(chime).toHaveBeenCalledTimes(2)
  rerender(<Told due={[{ ...tea, key: '3 b' }]} tell={tell} />) // it was put off
  expect(tell).toHaveBeenCalledTimes(2)
})

test('one that is due can be closed or put off', () => {
  const [done, later] = [vi.fn(), vi.fn()]
  render(<DueReminders due={[tea]} onDone={done} onLater={later} />)
  fireEvent.click(screen.getByText('In 10 minutes'))
  fireEvent.click(screen.getByText('Done'))
  expect([later.mock.calls, done.mock.calls]).toEqual([[[3]], [[3]]])
})

test('the window lists them, adds one and explains a wrong time', async () => {
  const sent: [string, unknown][] = []
  let refusal: string | null = 'That time is over.'
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    if (init.method !== 'POST') return Response.json([tea])
    sent.push([new URL(url).pathname, JSON.parse(String(init.body ?? 'null'))])
    return refusal ? Response.json({ detail: refusal }, { status: 422 }) : Response.json({})
  }))
  render(<RemindersDialog api={new Api('http://127.0.0.1:9', 'abc')} onClose={() => undefined} />)
  await screen.findByText('today at 18:00 · due now')
  fireEvent.change(screen.getByLabelText('Remind me of'), { target: { value: 'Rent' } })
  fireEvent.change(screen.getByLabelText('When'), { target: { value: '2027-01-31T18:00' } })
  fireEvent.change(screen.getByLabelText('How often'), { target: { value: 'weekly' } })
  fireEvent.click(screen.getByText('Add'))
  expect((await screen.findByRole('alert')).textContent).toBe('That time is over.')
  expect(screen.getByLabelText<HTMLInputElement>('Remind me of').value).toBe('Rent')
  refusal = null
  fireEvent.click(screen.getByText('Add'))
  await waitFor(() => expect(screen.getByLabelText<HTMLInputElement>('Remind me of').value).toBe(''))
  expect(sent[1]).toEqual(['/reminders', { text: 'Rent', at: '2027-01-31T18:00', repeats: 'weekly' }])
})

test('the morning card shows what the day holds until it is closed', () => {
  const close = vi.fn()
  render(<MorningCard lines={['09:00 Stand up', 'Not finished: Tidy, 1 of 3 steps']} onClose={close} />)
  expect(screen.getAllByRole('listitem').map((li) => li.textContent)).toHaveLength(2)
  fireEvent.click(screen.getByText('OK'))
  expect(close).toHaveBeenCalledOnce()
})
