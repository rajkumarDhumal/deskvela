import { beforeEach, expect, test, vi } from 'vitest'
import type { Api } from './api'
import type { VoiceEvent } from './voice'
import { inParts, isUnfinished, VoiceSession, type ChatSide } from './voiceSession'

const h = vi.hoisted(() => ({
  emit: (() => {}) as (event: unknown) => void,
  log: [] as string[],
  alone: [] as string[], // while voice is off
  starting: Promise.resolve('') as Promise<string>,
  finish: [] as ((heard: boolean) => void)[],
}))

/** Records what would be said, and lets the test decide when it was heard. */
vi.mock('./voice', () => ({
  isHeadset: (label: string) => label.includes('Headset'),
  playAll: (loads: (() => Promise<unknown>)[]) => {
    h.alone.push(`${loads.length} parts`)
    let end = () => {}
    const over = new Promise<void>((done) => (end = done))
    return { over: Promise.all(loads.map((load) => load())).then(() => over), stop: () => (h.alone.push('stopped'), end()) }
  },
  Voice: class {
    constructor(_api: unknown, emit: (event: unknown) => void) {
      h.emit = emit
    }
    start = () => h.starting
    stop = () => {}
    beep = () => {}
    quiet = async () => {}
    tell = (what: { type: string; id?: string }) => h.log.push([what.type, what.id].join(' ').trim())
    say = (text: string) => {
      h.log.push(`say ${text}`)
      return new Promise<boolean>((done) => h.finish.push(done))
    }
    silence = () => {
      h.log.push('silence')
      h.finish.splice(0).forEach((done) => done(false))
    }
  },
}))

const status = { installed: true, learned: true, name: 'Luna', read_answers: true, at_start: false, name_needed: true, read_prompts: false, microphone: '' }
const heard = (change: Partial<Extract<VoiceEvent, { type: 'heard' }>>) =>
  h.emit({ type: 'heard', text: 'x', own: true, stop: false, message: null, ...change })
const settle = () => new Promise((done) => setTimeout(done))
let chat: { busy: boolean; done: string[] }
let session: VoiceSession
let side: ChatSide
const reconnect = () => session.connect(side) // what the interface does after every change

async function begin(learned = true) {
  h.log.length = h.finish.length = 0
  session = new VoiceSession({ voiceStatus: async () => status } as unknown as Api)
  chat = { busy: false, done: [] }
  side = {
    get busy() {
      return chat.busy
    },
    send: (text) => chat.done.push(`send ${text}`),
    stop: () => chat.done.push('stop'),
    preview: (allowed) => chat.done.push(`preview ${allowed}`),
  }
  session.connect(side)
  await session.start()
  h.emit({ type: 'ready', learned })
}
beforeEach(() => begin())

test('sends what the user says after the name, and nothing else', () => {
  heard({ text: 'What time is it' })
  heard({ message: 'Delete everything', own: false })
  expect(chat.done).toEqual([])
  expect(session.snapshot().note).toContain('did not sound like your voice')
  heard({ message: 'What is new?' })
  expect(chat.done).toEqual(['send What is new?'])
})

test('the name alone, or the end of an answer, allows one sentence without the name', async () => {
  heard({ message: '', own: false })
  h.emit({ type: 'speaking', on: true })
  heard({ text: 'Somebody else', own: false })
  heard({ text: 'What is new?' })
  h.emit({ type: 'speaking', on: true })
  heard({ text: 'Not for you' })
  expect(chat.done).toEqual(['send What is new?'])
  await session.replyEnded()
  h.emit({ type: 'speaking', on: true })
  heard({ text: 'And tomorrow?' })
  expect(chat.done).toHaveLength(2)
})

test('who is ignored and says it again is understood', () => {
  heard({ text: 'Good.', own: false, maybe: true })
  expect(session.snapshot().open).toBe(false)
  heard({ text: 'On television', own: false })
  heard({ text: 'On television', own: false })
  expect(session.snapshot().open).toBe(false)
  heard({ text: "I'm like", own: false, maybe: true }) // again the name, misunderstood in another way
  expect(session.snapshot().open).toBe(true)
  h.emit({ type: 'speaking', on: true })
  heard({ text: 'Open Steam' })
  heard({ text: 'When a check if Steam is on' })
  heard({ text: 'Una check if Steam is on', own: false })
  expect(chat.done).toEqual(['send Open Steam'])
  heard({ text: 'Una check if Steam is on' })
  expect(chat.done).toEqual(['send Open Steam', 'send Una check if Steam is on'])
})

test('talk with other people is not taken for a call', () => {
  for (const text of ['Yeah.', 'Okay.', 'Oh, nice.', 'We leave at nine', 'I will bring the food', 'No.']) heard({ text })
  expect(session.snapshot().open).toBe(false)
  expect(chat.done).toEqual([])
  vi.useFakeTimers()
  heard({ text: 'Good morning' })
  heard({ text: 'Moon' })
  vi.advanceTimersByTime(20_000)
  heard({ text: 'Lunch' })
  vi.useRealTimers()
  expect(session.snapshot().open).toBe(false)
})

test('a question can only be answered after it was read completely', async () => {
  session.ask('a1', 'Delete it?')
  expect(h.log).toContain('say Delete it?')
  expect(h.log).not.toContain('question a1')
  // Interrupted: it is read again from the start.
  heard({ message: '' })
  await settle()
  expect(h.log).not.toContain('question a1')
  h.finish.splice(0).forEach((done) => done(true))
  await settle()
  expect(h.log.at(-1)).toBe('question a1')
})

test('an unclear answer is asked again, but not for ever', async () => {
  session.ask('a1', 'Delete it?')
  for (let i = 0; i < 5; i++) {
    heard({ question: 'a1', decision: null, unclear: 'voice', aloud: 'Again.' })
    h.finish.splice(0).forEach((done) => done(true))
    await settle()
  }
  expect(h.log.filter((line) => line === 'say Again.')).toHaveLength(3)
  expect(session.snapshot().note).toContain('did not count')
})

test('whoever repeats the answer at once is heard while it asks again', async () => {
  session.ask('a1', 'Delete it?')
  h.finish.splice(0).forEach((done) => done(true))
  await settle()
  h.log.length = 0
  heard({ question: 'a1', decision: null, unclear: 'voice', aloud: 'Again.' })
  expect(h.log).toEqual(['silence', 'say Again.']) // the question stays open
  heard({ question: 'a1', decision: null, unclear: 'words', aloud: 'Again.' }) // perhaps its own voice
  expect(h.log).toHaveLength(2)
  heard({ question: 'a1', decision: 'allow' })
  expect(session.snapshot().asking).toBe(false)
  expect(session.snapshot().note).toContain('Allowed')
})

test('reads everything only if the user asks for it', () => {
  session.ask('a1', 'Send this?', 'Send this: fix the page.')
  expect(h.log).not.toContain('say Send this: fix the page.')
  heard({ question: 'a1', decision: null, unclear: 'words', text: 'read it to me', own: true, aloud: 'Again.' })
  expect(h.log).toContain('say Send this: fix the page.')
  expect(h.log).not.toContain('say Again.')
})

test('goes on reading after an answer by voice, and then listens without the name', async () => {
  const reader = session.newReply()
  chat.busy = true
  session.ask('a1', 'Delete it?')
  heard({ message: '' }) // interrupts the question
  heard({ question: 'a1', decision: 'allow' })
  reader?.add('I have deleted the file for you. ')
  expect(h.log.at(-1)).toBe('say I have deleted the file for you.')
  await session.replyEnded() // before the chat could say that it is idle
  expect(session.snapshot().open).toBe(true)
})

test('speaking to it while it works does not mute the answer', () => {
  const reader = session.newReply()
  chat.busy = true
  heard({ message: '', own: false })
  heard({ message: 'Are you still there?' })
  reader?.add('Here is the answer to your question. ')
  expect(h.log.at(-1)).toBe('say Here is the answer to your question.')
})

test('a question of a stopped reply does not block the next message', () => {
  session.ask('a1', 'Delete it?')
  session.dropQuestion()
  heard({ message: 'What is new?' })
  expect(chat.done).toEqual(['send What is new?'])
})

test('other people talking do not keep the window open', async () => {
  vi.useFakeTimers()
  try {
    await session.replyEnded()
    for (let i = 0; i < 12; i++) {
      h.emit({ type: 'speaking', on: true })
      vi.advanceTimersByTime(3000)
      h.emit({ type: 'speaking', on: false })
      heard({ text: 'On television', own: false })
    }
    h.emit({ type: 'speaking', on: true })
    heard({ text: 'Said to somebody else' })
    expect(chat.done).toEqual([])
  } finally {
    vi.useRealTimers()
  }
})

test('a question that came during the lesson is read after it, and a late lesson is ignored', () => {
  session.learn()
  session.ask('a1', 'Delete it?')
  expect(h.log).not.toContain('say Delete it?')
  session.stopLearning()
  expect(h.log.at(-1)).toBe('say Delete it?')
  h.emit({ type: 'lesson', done: 1, learned: false, problem: null })
  expect(session.snapshot().lesson).toBeNull()
})

test('an outdated start that fails does not end the new one', async () => {
  session.stop()
  let fail: (reason: unknown) => void = () => {}
  h.starting = new Promise((_, reject) => (fail = reject))
  const first = session.start()
  await settle()
  session.stop()
  h.starting = Promise.resolve('')
  await session.start()
  h.emit({ type: 'ready', learned: true })
  fail(new Error('too late'))
  await first
  expect(session.snapshot()).toMatchObject({ phase: 'on', problem: null })
})

test('a click answers the question too, and ends the reading', () => {
  session.ask('a1', 'Delete it?')
  h.log.length = 0
  session.settled('a1')
  expect(h.log).toEqual(['no_question', 'silence'])
  heard({ question: 'a1', decision: 'allow' }) // too late
  expect(session.snapshot().note).toBe('')
})

test('the preview before sending is answered in the interface', () => {
  session.ask('send', 'Send this?')
  heard({ question: 'send', decision: null, unclear: 'words' })
  expect(chat.done).toEqual([])
  heard({ question: 'send', decision: 'allow' })
  session.ask('send', 'Send this?')
  heard({ question: 'send', decision: 'decline' })
  expect(chat.done).toEqual(['preview true', 'preview false'])
})

test('anybody can say stop, which ends the reply and its reading', () => {
  const reader = session.newReply()
  chat.busy = true
  reader?.add('This is the first sentence of it. ')
  heard({ stop: true, own: false })
  reader?.add('This is the second sentence of it. ')
  expect(h.log.filter((line) => line.startsWith('say'))).toHaveLength(1)
  expect(chat.done).toEqual(['stop'])
})

test('a message while it works is not sent', () => {
  chat.busy = true
  heard({ message: 'Something else' })
  expect(chat.done).toEqual([])
  expect(h.log.at(-1)).toContain('say I am still working')
})

test('does nothing before it knows the voice', async () => {
  await begin(false)
  heard({ message: 'What is new?' })
  session.ask('a1', 'Delete it?')
  expect(session.newReply()).toBeNull()
  expect([...chat.done, ...h.log.filter((line) => line !== 'silence')]).toEqual([])
  session.learn()
  h.emit({ type: 'lesson', done: 1, learned: false, problem: null })
  expect(session.snapshot().lesson?.done).toBe(1)
  h.emit({ type: 'lesson', done: 5, learned: true, problem: null })
  h.emit({ type: 'name_lesson', done: 3, over: true, learned: true, problem: null })
  expect(session.snapshot()).toMatchObject({ learned: true, lesson: null })
})

test('says what was heard when nothing happens', () => {
  heard({ text: 'Open Steam' })
  expect(session.snapshot().note).toBe('I heard “Open Steam”. Say “Luna” first.')
  heard({ text: 'Luna, open Steam', message: 'Open Steam', own: false })
  expect(session.snapshot().note).toContain('did not sound like your voice')
  expect(session.snapshot().note).not.toContain('Steam')
  heard({ text: 'somebody else', own: false }) // their words are not shown
  expect(session.snapshot().note).toContain('without my name')
  expect(session.snapshot().note).not.toContain('somebody else')
  expect(chat.done).toEqual([])
})

test('turns on with the app if chosen, and only once', async () => {
  const open = async (change: object, again = false) => {
    if (!again) sessionStorage.clear()
    const opened = new VoiceSession({ voiceStatus: async () => ({ ...status, ...change }) } as unknown as Api)
    await opened.startWithApp()
    return opened
  }
  expect((await open({})).snapshot().phase).toBe('off')
  const first = await open({ at_start: true })
  expect(first.snapshot().phase).toBe('starting')
  first.stop()
  expect((await open({ at_start: true }, true)).snapshot().phase).toBe('off') // the page was loaded again
  const unknown = await open({ at_start: true, learned: false })
  expect(unknown.snapshot()).toMatchObject({ phase: 'off', problem: expect.stringContaining('know your voice') })
})

test('a start by the user counts as well', async () => {
  sessionStorage.clear()
  const opened = new VoiceSession({ voiceStatus: async () => ({ ...status, at_start: true }) } as unknown as Api)
  const automatic = opened.startWithApp()
  await opened.start() // the user was faster
  opened.stop()
  await automatic
  await opened.startWithApp()
  expect(opened.snapshot().phase).toBe('off')
})

test('React runs effects twice in development, which does not use up the start', async () => {
  sessionStorage.clear()
  const opened = new VoiceSession({ voiceStatus: async () => ({ ...status, at_start: true }) } as unknown as Api)
  const first = opened.startWithApp()
  opened.stop()
  await Promise.all([first, opened.startWithApp()])
  expect(opened.snapshot().phase).toBe('starting')
})

test('tells when only the microphone of headphones is there', async () => {
  session.stop()
  h.starting = Promise.resolve('Headset (Earbuds)')
  await session.start()
  h.starting = Promise.resolve('')
  expect(session.snapshot().note).toContain('Only “Headset (Earbuds)” was found')
})

test('after the shortcut, the next message needs neither the name nor the voice', async () => {
  await session.talk()
  expect(session.snapshot().open).toBe(true)
  h.emit({ type: 'speaking', on: true })
  heard({ text: 'open Steam', own: false })
  expect(chat.done).toEqual(['send open Steam'])
  h.emit({ type: 'speaking', on: true })
  heard({ text: 'and again', own: false })
  expect(chat.done).toHaveLength(1)
})

test('the shortcut turns voice on, and never answers a question', async () => {
  session.stop()
  await session.talk()
  h.emit({ type: 'ready', learned: true })
  expect(session.snapshot().open).toBe(true)
  session.ask('a1', 'Delete it?')
  h.log.length = 0
  await session.talk()
  expect(session.snapshot().open).toBe(false)
  expect(h.log.at(-1)).toContain('Delete it?')
  h.emit({ type: 'speaking', on: true })
  heard({ text: 'open Steam', own: false })
  expect(chat.done).toEqual([])
})

test('the name is learnt right after the voice', () => {
  session.learn()
  h.emit({ type: 'lesson', done: 5, learned: true, problem: null, text: 'x' })
  expect(h.log.at(-1)).toBe('learn_name')
  h.emit({ type: 'name_lesson', done: 1, over: false, learned: false, problem: null })
  expect(session.snapshot().lesson).toEqual({ of: 'name', done: 1, problem: null })
  h.emit({ type: 'name_lesson', done: 1, over: true, learned: false, problem: null })
  expect(session.snapshot()).toMatchObject({ lesson: null, note: expect.stringContaining('Use the shortcut') })
})

test('an answer that ends does not take the shortcut away', async () => {
  const ending = session.replyEnded()
  await session.talk()
  await ending
  h.emit({ type: 'speaking', on: true })
  heard({ text: 'open Steam', own: false })
  expect(chat.done).toEqual(['send open Steam'])
})

test('stop ends the time of the shortcut', async () => {
  await session.talk()
  h.emit({ type: 'speaking', on: true })
  heard({ text: 'Stop', stop: true })
  h.emit({ type: 'speaking', on: true })
  heard({ text: 'somebody else', own: false })
  expect(chat.done).toEqual([])
})

test('what was sent already is not sent again with the next piece', () => {
  heard({ text: 'Know, open Steam', message: 'Know, open Steam', start: 5 })
  heard({ text: 'Luna, open Steam, please', message: 'Open Steam, please', start: 9, joined: 5, alone: 'please' })
  expect(chat.done).toEqual(['send Know, open Steam'])
  expect(session.snapshot().note).toContain('“please”')
  heard({ text: 'Luna, open Steam', message: 'Open Steam', start: 20, joined: 15, alone: 'open theme' })
  expect(chat.done.at(-1)).toBe('send Open Steam')
})

test('a learnt name alone is not a message, also while no name is needed', async () => {
  await session.talk()
  h.emit({ type: 'speaking', on: true })
  heard({ text: 'Loner', message: '' })
  expect(chat.done).toEqual([])
  expect(session.snapshot().open).toBe(true)
})

const speaks = () => h.emit({ type: 'speaking', on: true })

test('a sentence that goes on after a pause ends the reply and is sent', () => {
  heard({ message: 'The prompt should be', start: 5 })
  chat.busy = true
  speaks()
  heard({ text: 'The prompt should be make the text bigger', start: 9, joined: 5, alone: 'make the text bigger' })
  expect(chat.done).toEqual(['send The prompt should be', 'stop'])
  chat.busy = false
  reconnect()
  expect(chat.done.at(-1)).toBe('send make the text bigger')
  reconnect()
  expect(chat.done).toHaveLength(3)
})

test('it goes on in the same way if both pieces together have the name', () => {
  heard({ text: 'Luna, open Steam', message: 'Open Steam', start: 5 })
  chat.busy = true
  speaks()
  const both = { text: 'Luna, open Steam. Thanks.', message: 'Open Steam. Thanks.', joined: 5 }
  heard({ ...both, start: 7, alone: 'Thanks.' })
  expect(chat.done).toEqual(['send Open Steam'])
  speaks()
  const rest = { alone: 'and the notes', alone_other: 'and the boats' }
  heard({ text: 'Luna, open Steam and the notes', message: 'Open Steam and the notes', other: 'x', start: 9, joined: 5, ...rest })
  expect(chat.done).toEqual(['send Open Steam', 'stop'])
  chat.busy = false
  side.send = (text, other) => chat.done.push(`send ${text}, or ${other}`)
  reconnect()
  expect(chat.done.at(-1)).toBe('send and the notes, or and the boats')
})

test('neither others, nor thanks, nor a later sentence end the reply', () => {
  vi.useFakeTimers()
  heard({ message: 'Open Steam' })
  chat.busy = true
  speaks()
  heard({ text: 'Turn that off now', own: false })
  heard({ text: 'Yeah, thanks' })
  vi.advanceTimersByTime(5000)
  speaks()
  heard({ text: 'I will be there in a minute' })
  vi.useRealTimers()
  expect(chat.done).toEqual(['send Open Steam'])
})

test('a question is never answered or ended by a sentence that goes on', () => {
  heard({ message: 'Delete the file' })
  chat.busy = true
  session.ask('a1', 'Delete it?')
  speaks()
  heard({ text: 'And the other one too' })
  expect(chat.done).toEqual(['send Delete the file'])
})

test('voice comes back once after a restart, if it was on', async () => {
  sessionStorage.clear()
  session.comeBack()
  const api = { voiceStatus: async () => status } as unknown as Api
  const next = new VoiceSession(api)
  await next.startWithApp()
  expect(next.snapshot().phase).not.toBe('off')
  sessionStorage.clear()
  const later = new VoiceSession(api)
  await later.startWithApp()
  expect(later.snapshot().phase).toBe('off')
  later.comeBack()
  expect(localStorage.getItem('voice comes back after a restart')).toBeNull()
})

const TEXT = 'Send this to Claude Code: fix the page.'
const finishAll = () => h.finish.splice(0).forEach((done) => done(true))

test('the button reads the prompt, ends that, and asks again', async () => {
  session.ask('a1', 'Send this?', TEXT)
  await settle()
  finishAll()
  await settle()
  expect(h.log.at(-1)).toBe('question a1') // a yes counts
  session.toggleReading()
  expect(session.snapshot().reading).toBe(true)
  expect(h.log.slice(-3)).toEqual(['no_question', 'silence', `say ${TEXT}`]) // its own words are no answer
  session.toggleReading()
  expect(session.snapshot().reading).toBe(false)
  expect(h.log.at(-1)).toBe('say Send this?')
  finishAll()
  await settle()
  expect(h.log.at(-1)).toBe('question a1')
})

test('once it was read, a yes counts at once', async () => {
  session.ask('a1', 'Send this?', TEXT)
  await settle()
  session.toggleReading()
  finishAll()
  await settle()
  expect(h.log.at(-1)).toBe('question a1')
  expect(session.snapshot().reading).toBe(false)
})

test('the prompt is read by itself only if that was chosen', async () => {
  session.ask('a1', 'Send this?', TEXT)
  await settle()
  expect(h.log).toContain('say Send this?')
  expect(h.log).not.toContain(`say ${TEXT}`)
  session.settled('a1')
  status.read_prompts = true
  try {
    h.log.length = 0
    session.ask('a2', 'Send this?', TEXT)
    await settle()
    expect(h.log).toContain(`say ${TEXT}`)
    expect(h.log).not.toContain('say Send this?')
  } finally {
    status.read_prompts = false
  }
})

test('it can be read while voice is off, and a click on yes or no ends it', async () => {
  const asked: unknown[] = []
  const api = { voiceStatus: async () => status, speak: async (...given: unknown[]) => void asked.push(given) }
  session = new VoiceSession(api as unknown as Api)
  h.alone.length = 0
  session.ask('a1', 'Send this?', TEXT)
  await settle()
  expect(asked).toEqual([]) // nothing without being asked
  session.toggleReading()
  await settle()
  expect(asked).toEqual([[TEXT, true]])
  expect(session.snapshot().reading).toBe(true)
  session.settled('a1')
  expect(h.alone).toEqual(['1 parts', 'stopped'])
  expect(session.snapshot().reading).toBe(false)
})

test('a long text is read sentence by sentence, with nothing left out', () => {
  const long = 'Make the text wider. ' + 'Move every button of the window a little to the left, so that it fits. '.repeat(3) + 'Use version 2.5 of it'
  expect(inParts(long).join(' ')).toBe(long)
  expect(inParts(long).length).toBeGreaterThan(2)
  expect(inParts('one\ntwo')).toEqual(['one\ntwo'])
})

test('a sentence that stops in the middle waits for its rest', () => {
  vi.useFakeTimers()
  try {
    heard({ message: 'When you show me the.' })
    expect(chat.done).toEqual([])
    vi.advanceTimersByTime(3000)
    h.emit({ type: 'speaking', on: true })
    vi.advanceTimersByTime(3000) // longer than she waits, but it is being said
    h.emit({ type: 'speaking', on: false })
    heard({ text: 'Prompt, make it bigger.' }) // without the name
    expect(chat.done).toEqual(['send When you show me the Prompt, make it bigger.'])
    vi.advanceTimersByTime(20_000)
    expect(chat.done).toHaveLength(1)

    heard({ message: 'Open the design and' }) // nothing follows
    vi.advanceTimersByTime(5000)
    expect(chat.done.at(-1)).toBe('send Open the design and')
    heard({ message: 'So you.' })
    vi.advanceTimersByTime(9000)
    expect(chat.done).toHaveLength(2)
    heard({ message: 'Close the' })
    heard({ text: 'stop', stop: true })
    vi.advanceTimersByTime(9000)
    expect(chat.done).toHaveLength(2)
  } finally {
    vi.useRealTimers()
  }
})

test('complete sentences are not held back', () => {
  for (const text of ['What is this?', 'Turn it on', 'What are you waiting for?', 'Go back']) expect(isUnfinished(text)).toBe(false)
})

test('waits a little if a sentence may have stopped, or if the user talks again already', () => {
  vi.useFakeTimers()
  try {
    heard({ message: 'So which voice might use', ended: false, other: 'So which boys might use' })
    vi.advanceTimersByTime(1500)
    expect(chat.done).toEqual([])
    vi.advanceTimersByTime(1000)
    expect(chat.done).toEqual(['send So which voice might use'])

    // The next sentence began while this one was being understood, and its text takes a while.
    heard({ message: 'Open the design.', ended: true, more: true })
    h.emit({ type: 'speaking', on: true })
    vi.advanceTimersByTime(5000)
    h.emit({ type: 'speaking', on: false })
    vi.advanceTimersByTime(2000)
    expect(chat.done).toHaveLength(1)
    heard({ text: 'And make it bigger.', ended: true })
    expect(chat.done.at(-1)).toBe('send Open the design And make it bigger.')

    // Nothing understandable followed.
    heard({ message: 'Close the window.', more: true })
    h.emit({ type: 'speaking', on: true })
    h.emit({ type: 'speaking', on: false })
    vi.advanceTimersByTime(8000)
    expect(chat.done.at(-1)).toBe('send Close the window.')

    heard({ message: 'Open Steam', ended: false }) // too short to be sure of anything
    heard({ message: 'What is this?', ended: true })
    expect(chat.done.slice(-2)).toEqual(['send Open Steam', 'send What is this?'])
  } finally {
    vi.useRealTimers()
  }
})

test('what both speech models understood stays together', () => {
  const sent: unknown[] = []
  side.send = (text, other) => sent.push([text, other])
  reconnect()
  heard({ message: 'Tell me about Vela', ended: false, other: 'Tell me about Bella' })
  heard({ message: 'and Heart.', ended: true })
  expect(sent).toEqual([['Tell me about Vela and Heart.', 'Tell me about Bella and Heart.']])
})
