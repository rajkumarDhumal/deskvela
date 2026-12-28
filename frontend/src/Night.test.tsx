import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Api, Night } from './api'
import { NightPage } from './Night'

const offer = { project: 'garden', titles: ['Polite greeting'], careful: ['app/levels.py'], now: 'a', onto: 'b' }
let night: Night
const api = {
  night: async () => night,
  addNightItem: vi.fn(async () => {}),
  removeNightItem: vi.fn(async () => {}),
  startNight: vi.fn(async () => {}),
  stopNight: vi.fn(async () => {}),
  takeOverNight: vi.fn(async () => {}),
}
beforeEach(() => {
  vi.clearAllMocks()
  night = { running: false, waits: '', ended: '', projects: ['ai_ass', 'garden'], items: [], offers: [] }
})
afterEach(cleanup)
const show = () => render(<NightPage api={api as unknown as Api} />)

test('an item goes on the list of the chosen project, and an empty list cannot be started', async () => {
  show()
  expect((await screen.findByText<HTMLButtonElement>('Start the night shift')).disabled).toBe(true)
  fireEvent.change(screen.getByLabelText('New item'), { target: { value: 'Water the roses' } })
  fireEvent.change(screen.getByLabelText('Project'), { target: { value: 'garden' } })
  fireEvent.click(screen.getByText('Add'))
  expect(api.addNightItem).toHaveBeenCalledWith('Water the roses', 'garden')
  await waitFor(() => expect(screen.getByLabelText<HTMLTextAreaElement>('New item').value).toBe(''))
})

test('in the morning it says what needs the user, and takes the work over only on a click', async () => {
  night.items = [{ id: 1, text: 'Build the page', project: 'garden', state: 'needs you', note: 'It is there.', asks: 'Which address?', tests: '' }]
  night.offers = [offer]
  show()
  expect((await screen.findByText('For you:')).parentElement?.textContent).toContain('Which address?')
  expect(document.body.textContent).toContain('app/levels.py')
  expect(api.takeOverNight).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('Take the work over'))
  expect(api.takeOverNight).toHaveBeenCalledWith(offer)
})

test('while it works it can be stopped, and nothing can be taken over', async () => {
  night.running = true
  night.waits = 'The plan’s limit is reached. It goes on at 03:10.'
  night.items = [{ id: 1, text: 'Build the page', project: 'garden', state: 'working', note: '', asks: '', tests: '' }]
  night.offers = [offer]
  show()
  expect((await screen.findByRole('status')).textContent).toContain('03:10')
  expect(screen.getByText<HTMLButtonElement>('Take the work over').disabled).toBe(true)
  fireEvent.click(screen.getByText('Stop the night shift'))
  expect(api.stopNight).toHaveBeenCalled()
})
