import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Api } from './api'
import { Compare } from './Compare'
import type { VoiceSession } from './voiceSession'

const recorder = { take: vi.fn(), stop: vi.fn() }
const opened = vi.fn()
let opens = true
vi.mock('./voice', () => ({
  microphones: async () => [{ label: 'Array' }, { label: 'Buds' }],
  recordAll: async (found: { label: string }[]) => {
    opened(found.map((one) => one.label))
    if (!opens) throw new Error()
    return recorder
  },
}))

const result = { understood: 2, of: 2, wrong_words: 0, answers: 0, answers_of: 0, quiet: false, misheard: [], enough: true }
const api = {
  beginComparison: async () => ({ sentences: ['First one.', 'Second one.'] }),
  addToComparison: vi.fn(async () => {}),
  comparison: async () => [
    { ...result, microphone: 'Array' },
    { ...result, microphone: 'Buds', understood: 1, wrong_words: 0.25, misheard: [{ wanted: 'First one.', heard: 'Fir stone' }] },
  ],
  useComparison: vi.fn(async () => {}),
  deleteComparison: vi.fn(async () => {}),
}
const session = { snapshot: () => ({ phase: 'on' }), stop: vi.fn(), start: vi.fn(async () => {}) }
const use = vi.fn(async () => {})
const onChange = vi.fn()

beforeEach(() => {
  vi.clearAllMocks()
  opens = true
  recorder.take.mockReturnValue([{ microphone: 'Array', sound: new ArrayBuffer(2) }, { microphone: 'Buds', sound: new ArrayBuffer(2) }])
  render(<Compare api={api as unknown as Api} session={session as unknown as VoiceSession} recordings mine={async () => 'Buds'} onUse={use} onChange={onChange} />)
})
afterEach(cleanup)

test('reads each sentence once, records with all, and uses the one that is chosen', async () => {
  fireEvent.click(screen.getByText('Compare all my microphones'))
  expect(await screen.findByText('First one.')).toBeTruthy()
  expect(session.stop).toHaveBeenCalled() // she must not answer to what is read
  fireEvent.click(screen.getByText('Next'))
  expect(await screen.findByText('Second one.')).toBeTruthy()
  fireEvent.click(screen.getByText('Next'))
  expect(await screen.findByText(/understood you best/)).toBeTruthy()
  expect(api.addToComparison.mock.calls.map((call: unknown[]) => call.slice(0, 2))).toEqual([[0, 'Array'], [0, 'Buds'], [1, 'Array'], [1, 'Buds']])
  expect(screen.getByText(/was understood as “Fir stone”/)).toBeTruthy()
  expect(session.start).toHaveBeenCalledOnce() // voice was on before
  fireEvent.click(screen.getAllByText('Use this one')[0] as HTMLElement)
  await waitFor(() => expect(use).toHaveBeenCalledWith('Array'))
  expect(api.useComparison).toHaveBeenCalledWith('Array')
})

test('a misread sentence is recorded again', async () => {
  fireEvent.click(screen.getByText('Compare all my microphones'))
  fireEvent.click(await screen.findByText(/I misread it/))
  expect(recorder.take).toHaveBeenCalledTimes(2) // dropped
  expect(api.addToComparison).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('Cancel'))
  expect(recorder.stop).toHaveBeenCalled()
})

test('says so if the microphones cannot be opened, and turns voice on again', async () => {
  opens = false
  fireEvent.click(screen.getByText('Compare all my microphones'))
  expect((await screen.findByRole('alert')).textContent).toContain('could not be opened')
  expect(session.start).toHaveBeenCalled()
})

test('leaving the page while the microphones open closes them again', async () => {
  fireEvent.click(screen.getByText('Compare all my microphones'))
  cleanup()
  await waitFor(() => expect(recorder.stop).toHaveBeenCalled())
})

test('the recordings can be deleted', async () => {
  fireEvent.click(screen.getByText('Delete the recordings'))
  await waitFor(() => expect(onChange).toHaveBeenCalled())
  expect(api.deleteComparison).toHaveBeenCalled()
})

test('practises with the microphone that is in use alone', async () => {
  fireEvent.click(screen.getByText('Practise'))
  expect(await screen.findByText('First one.')).toBeTruthy()
  expect(opened).toHaveBeenLastCalledWith(['Buds'])
})
