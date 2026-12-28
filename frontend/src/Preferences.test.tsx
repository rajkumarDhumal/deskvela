import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { Api } from './api'
import { PreferenceSettings } from './Preferences'

const SAVED = {
  preferences: [{
    id: 'p1', name: 'Spotify', when_opened: true, text: 'Always open Spotify on the laptop screen',
    steps: [{ tool: 'open', arguments: { what: 'Spotify', screen: 'laptop' } }],
  }],
  tools: {
    open: { properties: {
      what: { type: 'string' }, screen: { type: 'string' },
      volume: { anyOf: [{ type: 'integer' }, { type: 'null' }] },
    } },
    sound: { properties: {
      mute: { anyOf: [{ type: 'boolean' }, { type: 'null' }] },
      media: { anyOf: [{ enum: ['play', 'pause'], type: 'string' }, { type: 'null' }] },
    } },
  },
}
const sent: { method: string; path: string; body: unknown }[] = []
let refusal: string | null = null

beforeEach(() => {
  sent.length = 0
  refusal = null
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    if (init.method === 'GET') return Response.json(SAVED)
    if (refusal) return Response.json({ detail: refusal }, { status: 422 })
    sent.push({
      method: String(init.method), path: new URL(url).pathname,
      body: init.body ? JSON.parse(String(init.body)) : null,
    })
    return new Response(null, { status: 204 })
  }))
  render(<PreferenceSettings api={new Api('http://127.0.0.1:9', 'abc')} />)
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('shows, changes and deletes a preference', async () => {
  await screen.findByText(/Always open Spotify/)
  fireEvent.click(screen.getByLabelText('Change Spotify'))
  fireEvent.change(screen.getByLabelText('Volume'), { target: { value: '30' } })
  fireEvent.change(screen.getByLabelText('Screen'), { target: { value: '' } })
  fireEvent.click(screen.getByText('Save'))
  await waitFor(() => expect(sent).toEqual([{
    method: 'PATCH', path: '/preferences/p1',
    body: {
      name: 'Spotify', when_opened: true,
      steps: [{ tool: 'open', arguments: { what: 'Spotify', volume: 30 } }],
    },
  }]))
  fireEvent.click(await screen.findByLabelText('Delete Spotify'))
  await waitFor(() => expect(sent[1]).toEqual({ method: 'DELETE', path: '/preferences/p1', body: null }))
})

test('adds words that start several steps', async () => {
  fireEvent.click(await screen.findByText('Add a preference'))
  fireEvent.change(screen.getByLabelText('When'), { target: { value: 'said' } })
  fireEvent.change(screen.getByLabelText('The words'), { target: { value: 'quiet please' } })
  fireEvent.change(screen.getByLabelText('Step 1'), { target: { value: 'sound' } })
  fireEvent.change(screen.getByLabelText('Mute'), { target: { value: 'off' } })
  fireEvent.change(screen.getByLabelText('Media'), { target: { value: 'pause' } })
  fireEvent.click(screen.getByText('Add step'))
  fireEvent.change(screen.getByLabelText('What'), { target: { value: 'Paint' } })
  fireEvent.click(screen.getByText('Save'))
  await waitFor(() => expect(sent[0]).toEqual({
    method: 'POST', path: '/preferences',
    body: {
      name: 'quiet please', when_opened: false,
      steps: [
        { tool: 'sound', arguments: { mute: false, media: 'pause' } },
        { tool: 'open', arguments: { what: 'Paint' } },
      ],
    },
  }))
})

test('explains what is wrong and keeps what was entered', async () => {
  fireEvent.click(await screen.findByText('Add a preference'))
  refusal = 'Step 1, open: what: Field required'
  fireEvent.click(screen.getByText('Save'))
  expect((await screen.findByRole('alert')).textContent).toBe(refusal)
  expect(screen.getByText('Save')).toBeTruthy()
})
