import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { Api, INSTRUCTIONS_CHANGED } from './api'
import { MemoryPage } from './Memory'
import { StoriesDialog } from './Stories'
import { StylePage } from './Style'

const NOTE = {
  id: 7, text: 'The user’s sister Priya lives in Pune', about: 'people', kind: 'fact', always: true,
  until: null, by_user: false, sent_to: ['ChatGPT'], past: false,
}
const TOWER = { id: 's1', name: 'Tower', characters: 'Mara', setting: '', style: '', notes: '', conversations: ['c1', 'c2'] }
const PROFILE = { id: 'companion', name: 'Companion', text: 'Be kind.', built_in: true, changed: false }
const PROMPT = { name: 'memory', title: 'Memory', text: 'Notes {memories}', own: 'Notes {memories}', changed: false, own_is_newer: false, keep: ['{memories}'] }
const CUSTOM = { ...PROMPT, name: 'custom', title: 'Custom instructions', text: 'Be playful.', own: 'Be playful.', keep: [] }
const ANSWERS: Record<string, unknown> = {
  '/memories': [NOTE], '/lessons': [{ id: 3, said: 'bell of the default', meant: 'make Bella the default' }], '/stories': [TOWER], '/profiles': [PROFILE], '/prompts': [CUSTOM, PROMPT],
  '/prompts/memory/versions': [{ id: 1, text: 'Older {memories}', created_at: '2026-12-26T00:00:00Z' }],
  '/settings': {
    memory: { enabled: true, learn: true },
    conversation: { profile: 'companion', humour: 'normal', directness: 'normal', formality: 'normal', freedom: true },
  },
}
let sent: string[] = []
let refusal: string | null = null
const api = new Api('http://127.0.0.1:9', 'abc')
const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))

beforeEach(() => {
  sent = []
  refusal = null
  HTMLDialogElement.prototype.showModal ??= function () { this.open = true }
  vi.stubGlobal('confirm', () => true)
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    const { pathname, search } = new URL(url)
    if (init.method === 'GET') return Response.json(ANSWERS[pathname])
    sent.push(`${init.method} ${pathname}${search} ${String(init.body ?? '')}`.trim())
    if (refusal) return Response.json({ detail: refusal }, { status: 422 })
    return Response.json({ path: 'C:\\Tower.md' })
  }))
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('notes are shown with what became of them, corrected and deleted', async () => {
  render(<MemoryPage api={api} />)
  await screen.findByText('People · told in every conversation, sent to ChatGPT')
  await click(`Change: ${NOTE.text}`)
  fireEvent.change(screen.getByLabelText('What she should know'), { target: { value: 'Priya lives in Delhi' } })
  await click('Save')
  await waitFor(() => expect(sent).toHaveLength(1))
  expect(sent[0]).toContain('PATCH /memories/7 {"text":"Priya lives in Delhi","about":"people","kind":"fact","always":true')
  await click(`Delete: ${NOTE.text}`)
  await click('Forget everything')
  fireEvent.change(screen.getByLabelText('She remembers'), { target: { value: 'asked' } })
  await waitFor(() => expect(sent.slice(1)).toEqual([
    'DELETE /memories/7', 'DELETE /memories', 'PATCH /settings {"memory":{"enabled":true,"learn":false}}',
  ]))
})

test('a note that may not be kept stays in the form, with the reason', async () => {
  render(<MemoryPage api={api} />)
  await click('Add a note')
  refusal = 'Passwords are never remembered.'
  fireEvent.change(screen.getByLabelText('What she should know'), { target: { value: 'The password is x' } })
  await click('Save')
  await screen.findByText(refusal)
  expect(screen.getByLabelText('What she should know')).toHaveProperty('value', 'The password is x')
})

test('personality, sliders, freedom and instructions are changed', async () => {
  render(<StylePage api={api} />)
  fireEvent.change(await screen.findByLabelText('Humour'), { target: { value: 'more' } })
  fireEvent.click(screen.getByLabelText('Conversational Freedom Mode'))
  await click('Her exact instructions')
  fireEvent.change(screen.getByLabelText('Instructions'), { target: { value: 'memory' } })
  await screen.findByText(/Keep \{memories\}/)
  const clickLast = (name: string) => fireEvent.click(screen.getAllByRole('button', { name }).slice(-1)[0] as HTMLElement) // the first is above
  clickLast('Earlier versions')
  await click('Show')
  clickLast('Save')
  await waitFor(() => expect(sent).toEqual([
    'PATCH /settings {"conversation":{"humour":"more"}}',
    'PATCH /settings {"conversation":{"freedom":false}}',
    'PATCH /prompts/memory {"text":"Older {memories}"}',
  ]))
  await click('Save to a file')
  await screen.findByText('Saved in C:\\Tower.md')
})

test('custom instructions are written at the top and can be emptied', async () => {
  render(<StylePage api={api} />)
  const box = await screen.findByLabelText<HTMLTextAreaElement>('Custom instructions')
  expect(box.value).toBe('Be playful.')
  expect(screen.queryByRole('option', { name: 'Custom instructions' })).toBeNull() // not a second time below
  fireEvent.change(box, { target: { value: '' } })
  await click('Save')
  await screen.findByText('Saved. It counts from your next message on.')
  expect(sent).toEqual(['PATCH /prompts/custom {"text":""}'])
})

test('a rule that Luna adds is shown at once, and never over what the user is writing', async () => {
  render(<StylePage api={api} />)
  const box = await screen.findByLabelText<HTMLTextAreaElement>('Custom instructions')
  const change = (text: string) => {
    ANSWERS['/prompts'] = [{ ...CUSTOM, text, changed: true }, PROMPT]
    fireEvent(window, new Event(INSTRUCTIONS_CHANGED))
  }
  change('Be playful.\n\n- Keep it short.')
  await waitFor(() => expect(box.value).toContain('- Keep it short.'))
  fireEvent.change(box, { target: { value: 'My own draft' } })
  change('Be playful.')
  await screen.findByText(/She changed this text while you were writing/)
  expect(box.value).toBe('My own draft')
  await click('Show hers')
  expect(box.value).toBe('Be playful.')
  ANSWERS['/prompts'] = [CUSTOM, PROMPT]
})

test('a story goes on, begins a new part, and is deleted', async () => {
  const played: unknown[] = []
  render(
    <StoriesDialog
      api={api}
      onPlay={(story, fresh) => played.push([story.name, fresh])}
      onDeleted={(story) => played.push(story.id)}
      onClose={() => {}}
    />,
  )
  await click('Play Tower')
  await click('New part of Tower')
  await click('Delete Tower')
  await waitFor(() => expect(played).toEqual([['Tower', false], ['Tower', true], 's1']))
  await click('New story')
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Island' } })
  await click('Save')
  await waitFor(() => expect(sent.at(-1)).toContain('POST /stories {"name":"Island"'))
})
