import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import type { Api } from './api'
import { VoicePage } from './VoiceControls'
import { VoiceSession } from './voiceSession'

const asked: [string, number][] = []
const saved: unknown[] = []
const played: string[] = []
let fails = false
const voices = ['Hannah', 'Amy', 'Zoe'].map((name) => ({ id: name.toLowerCase(), name, about: 'Piper' }))
let status = { voices, installed: true, learned: false, name: 'Luna', voice: 'hannah', speed: 1.05, speeds: {} as Record<string, number>, read_answers: true, at_start: false, name_needed: true, read_prompts: false, precise: true, precise_installed: true, microphone: '', words: ['Claude Code', 'Steam'], corrections: [{ heard: 'self-employment', meant: 'self-improvement' }] }

let page: () => { api: Api; session: VoiceSession }

beforeEach(() => {
  asked.length = saved.length = played.length = 0
  fails = false
  HTMLDialogElement.prototype.showModal ??= function () { this.open = true }
  const devices = ['Headset (Earbuds) (Bluetooth)', 'Microphone Array'].map((label) => ({
    kind: 'audioinput', deviceId: label, label,
  }))
  vi.stubGlobal('navigator', { mediaDevices: { enumerateDevices: async () => devices } })
  vi.stubGlobal('AudioContext', class {
    state = 'running'
    destination = {}
    decodeAudioData = async (data: ArrayBuffer) => new TextDecoder().decode(data)
    createBufferSource = () => {
      const source = { buffer: '', connect: () => {}, start: () => played.push(source.buffer) }
      return source
    }
    close = async () => {}
  })
  const api = {
    voiceStatus: async () => status,
    heardNames: async () => [{ id: 'vsco', shown: 'VSCO', meant: 'Visual Studio Code' }],
    forgetName: vi.fn(async () => {}),
    setVoice: async (change: { speeds?: Record<string, number> }) => {
      saved.push(change)
      status = { ...status, ...change, speeds: { ...status.speeds, ...change.speeds } }
    },
    voiceSample: async (voice: string, speed: number) => {
      asked.push([voice, speed])
      if (fails) throw new Error()
      return new TextEncoder().encode(`voice ${voice}`).buffer
    },
  } as unknown as Api
  page = () => ({ api, session: new VoiceSession(api) })
  render(<VoicePage {...page()} />)
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('a voice can be heard while voice is off, and when another one is chosen', async () => {
  fireEvent.click(await screen.findByText('Play sample'))
  await waitFor(() => expect(played).toEqual(['voice hannah']))
  const choice = screen.getByLabelText<HTMLSelectElement>('Voice', { selector: 'select' })
  expect([...choice.options].map((o) => o.text)).toEqual(['Hannah (Piper)', 'Amy (Piper)', 'Zoe (Piper)'])
  fireEvent.change(choice, { target: { value: 'zoe' } })
  await waitFor(() => expect(played).toEqual(['voice hannah', 'voice zoe']))
  expect(saved).toEqual([{ voice: 'zoe' }])
  fireEvent.change(await screen.findByLabelText('Speed of this voice'), { target: { value: '1.25' } })
  await waitFor(() => expect(asked.at(-1)).toEqual(['zoe', 1.25]))
})

test('a sample that fails is told, and can be tried again', async () => {
  fails = true
  fireEvent.click(await screen.findByText('Play sample'))
  expect(await screen.findByRole('alert')).toBeTruthy()
  expect(played).toEqual([])
  expect(screen.getByText<HTMLButtonElement>('Play sample').disabled).toBe(false)
})

test('every voice keeps its own speed', async () => {
  status = { ...status, voice: 'hannah', speeds: { zoe: 1.4 } }
  cleanup()
  const { api, session } = page()
  render(<VoicePage api={api} session={session} />)
  const speed = await screen.findByLabelText<HTMLSelectElement>('Speed of this voice')
  expect(speed.value).toBe('1.05')
  fireEvent.change(speed, { target: { value: '1.25' } })
  await waitFor(() => expect(asked).toEqual([['hannah', 1.25]]))
  expect(saved).toEqual([{ speeds: { hannah: 1.25 } }])
  fireEvent.change(screen.getByLabelText('Voice', { selector: 'select' }), { target: { value: 'zoe' } })
  await waitFor(() => expect(asked.at(-1)).toEqual(['zoe', 1.4]))
  await waitFor(() => expect(speed.value).toBe('1.4'))
})

test('the more accurate way of listening can be turned off', async () => {
  const box = await screen.findByLabelText<HTMLInputElement>(/Understand me more accurately/)
  expect(box.checked).toBe(true)
  fireEvent.click(box)
  await waitFor(() => expect(saved).toEqual([{ precise: false }]))
})

test('a prompt for Claude Code is read by itself only if the user wants that', async () => {
  const box = await screen.findByLabelText<HTMLInputElement>(/Read a prompt for Claude Code aloud/)
  expect(box.checked).toBe(false)
  fireEvent.click(box)
  await waitFor(() => expect(saved).toEqual([{ read_prompts: true }]))
})

test('the microphone of earbuds comes with a warning and a way out', async () => {
  const choice = await screen.findByLabelText('Microphone')
  expect(screen.queryByRole('note')).toBeNull()
  await screen.findByText('Headset (Earbuds) (Bluetooth)')
  fireEvent.change(choice, { target: { value: 'Headset (Earbuds) (Bluetooth)' } })
  expect((await screen.findByRole('note')).textContent).toContain('telephone quality')
  fireEvent.click(screen.getByText('Use Microphone Array'))
  await waitFor(() => expect(screen.queryByRole('note')).toBeNull())
  expect(saved.at(-1)).toEqual({ microphone: 'Microphone Array' })
})

test('voice can be told to turn on with the app', async () => {
  fireEvent.click(await screen.findByLabelText(/Turn on voice when the app starts/))
  await waitFor(() => expect(saved).toEqual([{ at_start: true }]))
  const box = screen.getByLabelText<HTMLInputElement>(/Turn on voice when the app starts/)
  await waitFor(() => expect(box.checked).toBe(true))
})

test('a name that was learned can be forgotten', async () => {
  expect((await screen.findByText('Visual Studio Code')).parentElement?.textContent).toBe('“VSCO” means Visual Studio Code')
  fireEvent.click(screen.getByLabelText('Forget “VSCO”'))
  await waitFor(() => expect(screen.queryByText('Visual Studio Code')).toBeNull())
})

test('words can be added and removed', async () => {
  const box = await screen.findByLabelText<HTMLInputElement>('New word')
  const add = async (word: string) => {
    fireEvent.change(box, { target: { value: word } })
    fireEvent.submit(box)
    await waitFor(() => expect(box.value).toBe(''))
  }
  await add('  War   Thunder ')
  await waitFor(() => expect(saved).toEqual([{ words: ['Claude Code', 'Steam', 'War Thunder'] }]))
  await add('steam') // is there already
  expect(saved.length).toBe(1)
  fireEvent.click(await screen.findByLabelText('Remove “Steam”'))
  await waitFor(() => expect(saved.at(-1)).toEqual({ words: ['Claude Code', 'War Thunder'] }))
})

test('misheard words can be corrected', async () => {
  fireEvent.change(await screen.findByLabelText('What I hear'), { target: { value: ' your  honor ' } })
  fireEvent.change(screen.getByLabelText('What you mean'), { target: { value: 'the others' } })
  fireEvent.submit(screen.getByLabelText('What I hear'))
  await waitFor(() => expect(saved).toEqual([{ corrections: [
    { heard: 'self-employment', meant: 'self-improvement' }, { heard: 'your honor', meant: 'the others' },
  ] }]))
  fireEvent.click(await screen.findByLabelText('Remove “self-employment”'))
  await waitFor(() => expect(saved.at(-1)).toEqual({ corrections: [{ heard: 'your honor', meant: 'the others' }] }))
})
