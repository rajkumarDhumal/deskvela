import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { Api } from './api'
import { BrowserSettings } from './Browser'

const calls: string[] = []
let status: Record<string, unknown>

beforeEach(() => {
  calls.length = 0
  status = {
    set_up: false, connected: false, all_sites: false, paused: false, enabled: true,
    trusted_sites: ['a.example'], extension: 'C:\\App\\extension',
  }
  vi.stubGlobal('fetch', vi.fn(async (_url: string, init: RequestInit) => {
    if (init.method !== 'GET') calls.push(`${init.method} ${String(init.body ?? '')}`.trim())
    if (init.method === 'POST') status = { ...status, set_up: true }
    return init.method === 'POST' ? new Response(null, { status: 204 }) : Response.json(status)
  }))
  render(<BrowserSettings api={new Api('http://127.0.0.1:9', 'abc')} />)
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('explains how to add the extension, and says what is missing', async () => {
  fireEvent.click(await screen.findByText('Connect Brave'))
  expect(await screen.findByText('C:\\App\\extension')).toBeTruthy()
  expect(calls).toEqual(['POST'])
  status = { ...status, connected: true }
  await waitFor(
    () => expect(screen.getByRole('status').textContent).toContain('Almost ready'),
    { timeout: 4000 },
  )
})

test('trusted sites are added and removed', async () => {
  status = { ...status, set_up: true, connected: true, all_sites: true }
  fireEvent.change(await screen.findByLabelText('Site to trust', {}, { timeout: 4000 }), {
    target: { value: ' b.example ' },
  })
  expect(screen.getByRole('status').textContent).toBe('Connected.')
  fireEvent.click(screen.getByText('Trust site'))
  await waitFor(() =>
    expect(calls).toEqual(['PATCH {"tools":{"trusted_sites":["a.example","b.example"]}}']),
  )
  fireEvent.click(screen.getByLabelText('Remove a.example'))
  await waitFor(() => expect(calls[1]).toBe('PATCH {"tools":{"trusted_sites":[]}}'))
})
