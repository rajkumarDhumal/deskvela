import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { Api } from './api'
import { ActionLog, ToolsPage } from './Tools'

const patches: unknown[] = []
let refusal: string | null = null

beforeEach(() => {
  patches.length = 0
  refusal = null
  HTMLDialogElement.prototype.showModal ??= function () { this.open = true }
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    const { pathname } = new URL(url)
    if (init.method === 'PATCH') {
      if (refusal) return Response.json({ detail: [{ field: 'tools', problem: refusal }] }, { status: 422 })
      patches.push(JSON.parse(String(init.body)))
      return Response.json({})
    }
    if (pathname === '/actions') {
      return Response.json([{
        id: '1', created_at: '2026-12-25T10:00:00Z', summary: 'Delete Work/x', state: 'done', approved: 1, sent_to_cloud: 1, sent_to_openai: 1, withheld: 0,
      }])
    }
    if (pathname === '/preferences') return Response.json({ preferences: [], tools: {} })
    return Response.json({ enabled: true, apps: true, level: 'everyday', confirms_all: false, folders: [{ path: '~/Work', full_path: 'C:\\Me\\Work', usable: true }] })
  }))
  render(<ToolsPage api={new Api('http://127.0.0.1:9', 'abc')} />)
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('the log shows what was done and who got it', async () => {
  render(<ActionLog api={new Api('http://127.0.0.1:9', 'abc')} />)
  expect((await screen.findByText(/Delete Work/)).textContent).toContain('you approved it')
  expect(screen.getByText(/shared with/).textContent).toContain('ChatGPT and Claude')
})

test('adds and removes folders', async () => {
  await screen.findByText('C:\\Me\\Work')
  fireEvent.change(screen.getByLabelText('Folder to approve'), { target: { value: '"D:\\Reports"' } })
  fireEvent.click(screen.getByText('Approve folder'))
  await waitFor(() => expect(patches).toEqual([{ tools: { folders: ['~/Work', 'D:\\Reports'] } }]))
  fireEvent.click(screen.getByText('Remove'))
  await waitFor(() => expect(patches[1]).toEqual({ tools: { folders: [] } }))
})

test('other programs can be switched off on their own', async () => {
  fireEvent.click(await screen.findByLabelText(/Include programs/))
  await waitFor(() => expect(patches).toEqual([{ tools: { apps: false } }]))
})

test('the access level is shown and can be changed', async () => {
  const everyday = await screen.findByLabelText<HTMLInputElement>(/^Everyday/)
  expect(everyday.checked).toBe(true)
  screen.getByText(/Passwords, payments and games are always left to you/)
  fireEvent.click(screen.getByLabelText(/^Look only/))
  await waitFor(() => expect(patches).toEqual([{ tools: { level: 'look' } }]))
})

test('explains why a folder is refused', async () => {
  await screen.findByText('C:\\Me\\Work')
  refusal = 'Value error, This is too broad.'
  fireEvent.change(screen.getByLabelText('Folder to approve'), { target: { value: 'C:' } })
  fireEvent.click(screen.getByText('Approve folder'))
  expect((await screen.findByRole('alert')).textContent).toBe('This is too broad.')
})
