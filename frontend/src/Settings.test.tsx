import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, beforeAll, expect, test, vi } from 'vitest'
import { Api } from './api'
import { Fold } from './Fold'
import { luna } from './luna'
import { SettingsDialog, type SettingsPage } from './Settings'
import { VoiceSession } from './voiceSession'

const windows = vi.hoisted(() => ({ starts: false }))
vi.mock('./backend', () => ({
  startsWithWindows: () => Promise.resolve(windows.starts),
  setStartsWithWindows: (on: boolean) => Promise.resolve((windows.starts = on)),
}))

afterEach(cleanup)
beforeAll(() => {
  HTMLDialogElement.prototype.showModal ??= function () { this.open = true }
})

function Shown({ onLuna = () => undefined, onClose = () => undefined }: { onLuna?: () => void; onClose?: () => void }) {
  const [page, setPage] = useState<SettingsPage>('general')
  const api = new Api('http://127.0.0.1:9', 'abc')
  const answers = <p>ChatGPT or Claude</p>
  return (
    <SettingsDialog
      api={api} voice={new VoiceSession(api)} answers={answers} page={page} lunaShown
      onLuna={onLuna} onPage={setPage} onClose={onClose}
    />
  )
}

test('one window has a page for each subject', () => {
  const close = vi.fn()
  render(<Shown onClose={close} />)
  expect(screen.getByRole('region', { name: 'General' })).toBeTruthy()
  expect(screen.getByText('ChatGPT or Claude')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Activity' }))
  expect(screen.getByRole('region', { name: 'Activity' })).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Activity' }).getAttribute('aria-current')).toBe('page')
  expect(screen.queryByLabelText('Start with Windows')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Close' }))
  expect(close).toHaveBeenCalledOnce()
})

test('starting with Windows is off until the user wants it, and can be turned off again', async () => {
  const luna = vi.fn()
  render(<Shown onLuna={luna} />)
  const box = screen.getByLabelText<HTMLInputElement>('Start with Windows')
  await vi.waitFor(() => expect(box.disabled).toBe(false))
  expect(box.checked).toBe(false)
  fireEvent.click(box)
  await vi.waitFor(() => expect(box.checked).toBe(true))
  fireEvent.click(box)
  await vi.waitFor(() => expect(box.checked).toBe(false))
  expect(windows.starts).toBe(false)
  fireEvent.click(screen.getByLabelText(/Show her over/))
  expect(luna).toHaveBeenCalledWith(false)
})

test('her look is told to her window at once, and kept', () => {
  render(<Shown />)
  const choice = screen.getByLabelText<HTMLSelectElement>('How she looks')
  expect(choice.value).toBe('wave')
  fireEvent.change(choice, { target: { value: 'face' } })
  expect(luna.look).toBe('face')
  expect(localStorage.getItem('look of luna')).toBe('face')
  fireEvent.change(choice, { target: { value: 'wave' } })
  expect(luna.look).toBe('wave')
})

test('the outline of her words is told to her window at once, and kept', () => {
  render(<Shown />)
  const slider = screen.getByLabelText<HTMLInputElement>(/Outline around her words/)
  expect(slider.value).toBe('4')
  fireEvent.change(slider, { target: { value: '5.5' } })
  expect(luna.outline).toBe(5.5)
  expect(localStorage.getItem('outline of the words of luna')).toBe('5.5')
})

test('a rarely used part is one line until it is opened, and keeps what was typed in it', () => {
  function Text() {
    const [text, setText] = useState('')
    return <input aria-label="Text" value={text} onChange={(event) => setText(event.target.value)} />
  }
  render(<Fold lazy title="More" about="What is in it"><Text /></Fold>)
  const line = screen.getByRole('button', { name: 'More' })
  expect(line.getAttribute('aria-expanded')).toBe('false')
  expect(screen.queryByLabelText('Text')).toBeNull() // nothing is loaded for it yet
  fireEvent.click(line)
  expect(line.getAttribute('aria-expanded')).toBe('true')
  fireEvent.change(screen.getByRole('textbox', { name: 'Text' }), { target: { value: 'half a word' } })
  fireEvent.click(line)
  expect(screen.queryByRole('textbox', { name: 'Text' })).toBeNull() // hidden
  fireEvent.click(line)
  expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Text' }).value).toBe('half a word')
})
