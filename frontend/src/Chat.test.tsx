import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { Api, readLines, type ChatEvent, type Conversation, type Mode } from './api'
import { Chat } from './Chat'
import type { Developer, Work } from './board'
import { luna, START, type LunaState } from './luna'
import { VoiceSession } from './voiceSession'

vi.mock('./pictures', async (original) => ({
  ...(await original<object>()),
  toPicture: async (file: File) => `data:image/jpeg;base64,${file.name}`,
}))

beforeEach(() => {
  HTMLDialogElement.prototype.showModal ??= function () { this.open = true }
})
afterEach(() => {
  listed = []
  cleanup()
  vi.unstubAllGlobals()
})

const encoder = new TextEncoder()
let listed: Conversation[] = []
const OLD = [{ id: 'o1', role: 'user', content: 'An old question', status: 'complete' }]

/** A fake backend: /chat streams the given events and then stays open until aborted if `hang`. */
function backend(events: ChatEvent[], hang = false, refusal: object | null = null, mode: Mode = 'chatgpt', developer?: Developer) {
  const calls: { path: string; body: unknown }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init: RequestInit) => {
    const path = new URL(url).pathname
    if (init.method !== 'GET') {
      calls.push({ path, body: init.body ? JSON.parse(String(init.body)) : null })
    }
    if (path !== '/chat') return Response.json(path === '/conversations' ? listed : path.endsWith('/messages') ? OLD : path.endsWith('/task') ? null : {})
    if (refusal && !JSON.parse(String(init.body)).target) {
      return Response.json({ detail: refusal }, { status: 409 })
    }
    return new Response(new ReadableStream({
      start(controller) {
        for (const event of events) controller.enqueue(encoder.encode(JSON.stringify(event) + '\n'))
        if (!hang) controller.close()
        init.signal?.addEventListener('abort', () =>
          controller.error(new DOMException('aborted', 'AbortError')))
      },
    }))
  }))
  render(<Chat api={new Api('http://127.0.0.1:9', 'abc')} mode={mode} developer={developer} />)
  return calls
}
function say(text: string) {
  const box = screen.getByLabelText('Message')
  fireEvent.change(box, { target: { value: text } })
  fireEvent.keyDown(box, { key: 'Enter' })
}
const start: ChatEvent = {
  type: 'start', conversation_id: 'c1', provider: 'local', model: 'm', reason: '',
}
const done: ChatEvent = {
  type: 'done', model: 'm', stop_reason: 'stop', output_tokens: 2, tokens_per_second: 9.5,
}

test('streams a reply and continues the same conversation', async () => {
  const calls = backend([start, { type: 'text', text: 'Hel' }, { type: 'text', text: 'lo' }, done])
  say('Hi')
  await screen.findByText('Hello')
  await screen.findByText('9.5 tokens/s')
  say('Again')
  await waitFor(() => expect(calls).toHaveLength(2))
  expect(calls.map((c) => c.body)).toEqual([
    { text: 'Hi', conversation_id: null },
    { text: 'Again', conversation_id: 'c1' },
  ])
})

test('Shift+Enter does not send', () => {
  const calls = backend([])
  const box = screen.getByLabelText('Message')
  fireEvent.change(box, { target: { value: 'Hi' } })
  fireEvent.keyDown(box, { key: 'Enter', shiftKey: true })
  expect(calls).toHaveLength(0)
})

test('Stop keeps the partial text and marks it', async () => {
  backend([start, { type: 'text', text: 'Partial' }], true)
  say('Hi')
  await screen.findByText('Partial')
  fireEvent.click(screen.getByText('Stop'))
  await screen.findByText('Stopped')
  expect(screen.getByText('Partial')).toBeTruthy()
  expect(screen.getByText('Send to ChatGPT')).toBeTruthy()
})

test('sends nothing while nobody is chosen', async () => {
  const calls = backend([], false, null, 'local')
  say('Hi')
  expect((await screen.findByRole('alert')).textContent).toContain('Choose ChatGPT or Claude')
  expect(screen.getByLabelText<HTMLTextAreaElement>('Message').value).toBe('Hi')
  expect(calls).toHaveLength(0)
})

const asked = {
  code: 'approval_required', message: 'Nothing has been sent yet.', approval: 'abc123',
  reasons: ['The text seems to contain a password or key.'],
  messages: [{ role: 'system', content: 'Be kind' }, { role: 'user', content: 'password: x' }],
  also_sent: ['your email'], target: 'cloud', service: 'Claude', passes_on: false,
}

test('shows who wrote what when ChatGPT hands a task to Claude', async () => {
  const author = (provider: string, model: string, previous_status: 'complete' | 'failed' = 'complete'): ChatEvent =>
    ({ type: 'author', provider, model, previous_status })
  backend([
    { ...start, provider: 'chatgpt-codex', model: 'gpt-x' } as ChatEvent,
    author('claude-cli', 'opus'), // ChatGPT wrote nothing before, so there is no empty message
    { type: 'text', text: 'The cause is' }, { type: 'text', text: ' a lock.' },
    { type: 'model', model: 'claude-opus-x' },
    author('chatgpt-codex', 'gpt-x'), { type: 'text', text: 'Shall I fix it?' },
    { ...done, model: 'gpt-x' } as ChatEvent,
  ])
  say('Why?')
  await screen.findByText('Answer again')
  const replies = screen.getAllByRole('listitem').filter((item) => item.className === 'assistant')
  expect(replies.map((item) => item.textContent)).toEqual([
    'AssistantThe cause is a lock.Claude (claude-opus-x)Copy', 'AssistantShall I fix it?ChatGPT (gpt-x)CopyAnswer againBranch',
  ])

  cleanup()
  backend([
    { ...start, provider: 'chatgpt-codex', model: 'gpt-x' } as ChatEvent,
    author('claude-cli', 'opus'), { type: 'text', text: 'Half an ans' },
    author('chatgpt-codex', 'gpt-x', 'failed'), { type: 'text', text: 'My own attempt.' },
    { ...done, model: 'gpt-x' } as ChatEvent,
  ])
  say('Why?')
  await screen.findByText('My own attempt.')
  expect(screen.getByText('Half an ans').closest('li')?.textContent).toContain('Incomplete')
})

test('shows what would be sent, and sends only that after approval', async () => {
  const fromClaude: ChatEvent = { ...start, provider: 'claude-cli', model: 'opus' } as ChatEvent
  const calls = backend(
    [fromClaude, { type: 'text', text: 'Hello' }, { ...done, model: 'claude-x' } as ChatEvent], false, asked)
  say('password: x')
  const dialog = await screen.findByRole('dialog')
  for (const part of ['Be kind', 'password: x', 'your email']) expect(dialog.textContent).toContain(part)
  fireEvent.click(screen.getByText('Send to Claude'))
  await screen.findByText('Claude (claude-x)')
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(calls[1]?.body).toEqual(
    { text: 'password: x', conversation_id: null, target: 'cloud', approval: 'abc123' })
})

test('a refused approval sends nothing and gives the text back', async () => {
  const calls = backend([], false, asked)
  say('password: x')
  await screen.findByRole('dialog')
  fireEvent.click(screen.getByText('Cancel'))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(screen.getByLabelText<HTMLTextAreaElement>('Message').value).toBe('password: x')
  expect(screen.getByText('What’s on your mind?')).toBeTruthy()
  expect(calls).toHaveLength(1)
})

const waiting: ChatEvent = {
  type: 'action',
  action: {
    id: 'a1', state: 'waiting', summary: 'Create Work/todo.txt', detail: 'milk', notes: ['Careful'],
    choices: ['allow', 'decline'],
  },
}

test('an action shows exactly what it will do and sends the decision', async () => {
  const calls = backend([start, waiting], true)
  say('Make a list')
  await screen.findByText('Create Work/todo.txt')
  const details = screen.getByText('Details').closest('details')
  for (const text of ['milk', 'Careful']) expect(details?.contains(screen.getByText(text))).toBe(true)
  expect(screen.queryByText(/Allow all reading/)).toBeNull()
  expect(screen.getByText(/Nothing happens until you allow it/)).toBeTruthy()
  fireEvent.click(screen.getByText('Allow'))
  await waitFor(() =>
    expect(calls.at(-1)).toEqual({ path: '/actions/a1/decision', body: { decision: 'allow' } }))
})

test('a finished action replaces its question, and Stop closes an open one', async () => {
  const done1: ChatEvent = {
    type: 'action', action: { id: 'a1', state: 'done', summary: 'Create Work/todo.txt', result: 'Created.' },
  }
  const open: ChatEvent = {
    type: 'action', action: { id: 'a2', state: 'waiting', summary: 'Delete x', choices: ['allow'] },
  }
  backend([start, waiting, done1, open], true)
  say('Go')
  await screen.findByText('Created.')
  expect(screen.getAllByText(/Create Work/)).toHaveLength(1)
  fireEvent.click(screen.getByText('Stop'))
  await screen.findByText('Stopped')
  expect(screen.queryByText('Allow')).toBeNull()
})

test('events split inside a multi-byte character are decoded correctly', async () => {
  const bytes = encoder.encode('{"type":"text","text":"é"}\n')
  const cut = bytes.indexOf(0xc3) + 1
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      controller.enqueue(bytes.slice(0, cut))
      controller.enqueue(bytes.slice(cut))
      controller.close()
    },
  })
  const events: ChatEvent[] = []
  for await (const event of readLines(stream)) events.push(event)
  expect(events).toEqual([{ type: 'text', text: 'é' }])
})

test('a question reaches Luna’s window, and only the answer to that question counts', async () => {
  const window = new BroadcastChannel('luna')
  let state = START
  window.onmessage = ({ data }: MessageEvent<{ type: string; state: LunaState }>) => {
    if (data.type === 'state') state = data.state
  }
  const question: ChatEvent = {
    type: 'action',
    action: { id: 'd1', tool: 'delete_file', state: 'waiting', summary: 'Delete Work/old.txt', choices: ['allow', 'decline'] },
  }
  const calls = backend([start, question], true)
  say('Delete old.txt')
  await waitFor(() => expect(state.ask).toMatchObject({ id: 'd1', title: 'Delete Work/old.txt?', yes: 'Yes, delete' }))
  window.postMessage({ type: 'answer', id: 'an older question', yes: true })
  window.postMessage({ type: 'answer', id: 'd1', yes: false })
  await waitFor(() => expect(calls.at(-1)?.path).toBe('/actions/d1/decision'))
  expect(calls.filter((c) => c.path.includes('decision')).map((c) => c.body)).toEqual([{ decision: 'decline' }])
  window.postMessage({ type: 'stop' })
  await screen.findByText('Stopped')
  await waitFor(() => expect(state).toMatchObject({ ask: null, phase: 'idle', moment: { mode: 'stopped' } }))
  window.close()
})

test('Luna’s window learns where a step happens and when all is done', async () => {
  const window = new BroadcastChannel('luna')
  const seen: LunaState[] = []
  window.onmessage = ({ data }: MessageEvent<{ type: string; state: LunaState }>) => {
    if (data.type === 'state') seen.push(data.state)
  }
  const step = { id: 's1', tool: 'click', summary: 'Click “Send”', area: [1, 2, 3, 4] as [number, number, number, number] }
  backend([start, { type: 'action', action: { ...step, state: 'running' } },
    { type: 'action', action: { ...step, state: 'done' } }, { type: 'text', text: 'Sent.' }, done])
  say('Send it')
  await waitFor(() => expect(seen.at(-1)).toMatchObject({ phase: 'idle', moment: { mode: 'done' } }))
  expect(seen.some((s) => s.step?.area?.join() === '1,2,3,4')).toBe(true)
  window.close()
})

test('an answer can be copied and given again, and a failed try keeps the old one', async () => {
  const written = vi.fn(async () => {})
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: written } })
  const calls = backend([start, { type: 'text', text: 'Hello' }, done])
  say('Hi')
  await screen.findByText('Hello')
  fireEvent.click(await screen.findByText('Copy'))
  await screen.findByText('Copied')
  expect(written).toHaveBeenCalledWith('Hello')
  fireEvent.click(screen.getByText('Answer again'))
  await waitFor(() => expect(calls).toHaveLength(2))
  expect(calls[1]?.body).toEqual({ text: 'Hi', conversation_id: 'c1', again: true })
  await screen.findByText('Answer again')
  expect(screen.getAllByText('Hi')).toHaveLength(1)
  expect(screen.getAllByText('Hello')).toHaveLength(1)
})

test('what did something is not offered again', async () => {
  const action = { id: 'a', tool: 'open', state: 'done' as const, summary: 'Open Steam' }
  backend([start, { type: 'action', action }, { type: 'text', text: 'Opened' }, done])
  say('Open Steam')
  await screen.findByText('Copy')
  expect(screen.queryByText('Answer again')).toBeNull()
})

test('an earlier message is changed in a copy, and a failure leaves everything as it was', async () => {
  const calls = backend([{ ...start, question_id: 'q1' }, { type: 'text', text: 'Hello' }, done])
  say('Hi')
  fireEvent.click(await screen.findByText('Edit'))
  const box = screen.getByLabelText<HTMLTextAreaElement>('Message')
  await waitFor(() => expect(box.value).toBe('Hi'))
  screen.getByText(/changing an earlier message/)
  fireEvent.click(screen.getByText('Cancel'))
  expect(box.value).toBe('')

  fireEvent.click(screen.getByText('Edit'))
  await screen.findByText(/changing an earlier message/)
  say('Good morning')
  await waitFor(() => expect(calls).toHaveLength(2))
  expect(calls[1]?.body).toEqual({ text: 'Good morning', conversation_id: 'c1', edit: 'q1' })
  await screen.findByText('Edit')
  expect(screen.queryByText('Hi')).toBeNull()
  expect(screen.queryByText(/changing an earlier message/)).toBeNull()

  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ detail: 'No.' }, { status: 409 })))
  fireEvent.click(screen.getByText('Edit'))
  await screen.findByText(/changing an earlier message/)
  say('Good evening')
  await screen.findByText('No.')
  expect(screen.getByText('Good morning').className).toBe('text')
  expect(box.value).toBe('Good evening')
  screen.getByText(/changing an earlier message/)
})

test('a branch goes on in a copy up to that answer', async () => {
  const calls = backend([{ ...start, question_id: 'q1' }, { type: 'text', text: 'Hello' }, done])
  say('Hi')
  fireEvent.click(await screen.findByText('Branch'))
  await waitFor(() => expect(calls.at(-1)).toEqual({ path: '/conversations/c1/branch', body: { message_id: 'q1' } }))
})

test('a picture is pasted, can be removed, and is sent and kept when the message is changed', async () => {
  const calls = backend([{ ...start, question_id: 'q1' }, { type: 'text', text: 'A cat' }, done])
  const box = screen.getByLabelText('Message')
  const files = ['one', 'two'].map((name) => new File(['x'], name, { type: 'image/png' }))
  fireEvent.paste(box, { clipboardData: { files } })
  fireEvent.click(await screen.findByLabelText('Remove picture 1'))
  expect(screen.getAllByRole('img')).toHaveLength(1)
  fireEvent.click(screen.getByText('Send to ChatGPT'))
  await screen.findByText('A cat')
  const pictures = ['data:image/jpeg;base64,two']
  expect(calls[0]?.body).toEqual({ text: 'What do you see in this picture?', conversation_id: null, pictures })
  expect(screen.queryByLabelText('Pictures to send')).toBeNull()

  fireEvent.click(await screen.findByText('Edit'))
  await screen.findByLabelText('Pictures to send')
  say('Which breed?')
  await waitFor(() => expect(calls).toHaveLength(2))
  expect(calls[1]?.body).toEqual({ text: 'Which breed?', conversation_id: 'c1', edit: 'q1', pictures })
})

test('the app goes on in the last conversation, but not in a story', async () => {
  listed = [
    { id: 's1', title: 'A story', updated_at: '3', story_id: 's' },
    { id: 'c7', title: 'The last one', updated_at: '2' },
    { id: 'c6', title: 'An older one', updated_at: '1' },
  ]
  const calls = backend([start, done])
  await screen.findByText('An old question')
  say('Go on')
  await waitFor(() => expect(calls[0]?.body).toMatchObject({ conversation_id: 'c7', text: 'Go on' }))
})

test('a new conversation is opened when the user asks for it, without asking the AI', async () => {
  listed = [{ id: 'c7', title: 'The last one', updated_at: '2' }]
  const calls = backend([start, { type: 'text', text: 'A joke.' }, done])
  await screen.findByText('An old question')
  say('Open a new chat')
  await waitFor(() => expect(screen.queryByText('An old question')).toBeNull())
  expect(calls).toEqual([])
  expect(screen.getByLabelText<HTMLTextAreaElement>('Message').value).toBe('')
  fireEvent.click(screen.getByText('The last one'))
  await screen.findByText('An old question')
  say('New chat and tell me a joke')
  await screen.findByText('A joke.')
  expect(calls[0]?.body).toMatchObject({ conversation_id: null, text: 'tell me a joke' })
  expect(screen.queryByText('An old question')).toBeNull()
})

test('what was too long around a prompt is replaced by the short text', async () => {
  backend([start, { type: 'text', text: 'I will now ask for a login page:' }, { type: 'rewrite', text: '' }, { type: 'text', text: 'Sent.' }, done])
  say('Build it')
  await screen.findByText('Sent.')
  expect(screen.queryByText(/login page/)).toBeNull()
})

test('Luna turns the microphone on at once, and off after her answer', async () => {
  const on = vi.spyOn(VoiceSession.prototype, 'start').mockResolvedValue()
  const off = vi.spyOn(VoiceSession.prototype, 'stop').mockReturnValue()
  const step = (summary: string, state: 'running' | 'done') =>
    ({ type: 'action', action: { id: summary, tool: 'microphone', summary, detail: '', notes: [], choices: [], state, result: null } }) as unknown as ChatEvent
  backend([start, step('Turn the microphone on', 'running'), step('Turn the microphone on', 'done'), { type: 'text', text: 'On.' }, done])
  say('Mic on')
  await screen.findByText('On.')
  expect(on).toHaveBeenCalledTimes(1)
  expect(off).not.toHaveBeenCalled()
  cleanup()
  backend([start, step('Turn the microphone off', 'running'), step('Turn the microphone off', 'done'), { type: 'text', text: 'Off.' }, done])
  say('Mic off')
  await waitFor(() => expect(off).toHaveBeenCalled())
  vi.restoreAllMocks()
})

test('she hides with her window once she has said so, shows a question then, and comes back', async () => {
  const told = vi.spyOn(luna, 'show')
  const hidden = () => told.mock.calls.findLast(([change]) => 'hidden' in change)?.[0].hidden
  const self = (to: object) => ({ type: 'action', action: { id: crypto.randomUUID(), tool: 'show_yourself', state: 'done', summary: 'Hide yourself', result: '', to } }) as unknown as ChatEvent
  backend([start, self({ figure: 'hide', window: 'hide' }), { type: 'text', text: 'Bye.' }, done])
  say('Luna, hide')
  await waitFor(() => expect(hidden()).toBe(true))
  expect(localStorage.getItem('luna is hidden')).not.toBe('yes') // only until the app starts again
  cleanup()
  backend([start, self({ figure: 'hide' }), self({ figure: 'show' }), { type: 'text', text: 'Hi.' }, done])
  say('Come back')
  await screen.findByText('Hi.')
  vi.restoreAllMocks()
})

const work: Work = { project: 'shop', state: 'working', topics: [], more: 0, percent: null, steps: [], call: '', asks: '', answer: null }

test('in Developer mode, “show it” opens the whole answer without asking anyone, and a new answer closes it', async () => {
  const told = vi.spyOn(luna, 'tell')
  const board = () => told.mock.calls.findLast(([change]) => 'board' in change)?.[0].board
  const calls = backend([start, { type: 'text', text: 'A long answer.' }, done], false, null, 'chatgpt', { work, place: null })
  say('Explain it')
  await waitFor(() => expect(board()?.answer).toMatchObject({ from: 'My answer', text: 'A long answer.' }))
  await screen.findByText('9.5 tokens/s')
  say('show it')
  await waitFor(() => expect(board()?.full).toBe(true))
  say('Luna, close it.')
  await waitFor(() => expect(board()?.full).toBe(false))
  expect(calls.filter((call) => call.path === '/chat')).toHaveLength(1)
  say('show it')
  await waitFor(() => expect(board()?.full).toBe(true))
  say('And now?')
  await waitFor(() => expect(calls.filter((call) => call.path === '/chat')).toHaveLength(2))
  await waitFor(() => expect(board()?.full).toBe(false))
  told.mockRestore()
})

test('without Developer mode, “show it” is a message like any other', async () => {
  const calls = backend([start, { type: 'text', text: 'Hello' }, done])
  say('show it')
  await waitFor(() => expect(calls.map((call) => call.path)).toContain('/chat'))
})
