import type { Saying } from './luna'
import type { Api } from './api'
import { Reader } from './reader'
import { isHeadset, playAll, Voice, type Heard, type VoiceEvent } from './voice'

const FOLLOW_UP_MS = 30_000 // after an answer, the name is not needed for this long
const CALLED_MS = 8000 // and after the name alone
const CONTINUES_MS = 4000 // a sentence that begins so soon after one that was sent belongs to it
const HOLD_MS = 4000 // how long the rest of a sentence that stops in the middle is waited for
const MAYBE_MS = 2000 // and of one that may have stopped there
const UNDERSTAND_MS = 3000 // from the end of a sentence until its text is there
const LONGEST_HOLD_MS = 25_000 // if a television keeps talking
const REPEAT_MS = 12_000 // who is ignored says it again within this time
// Said to other people all the time, so never taken for the name.
const TALK = new Set('yes yeah yep yup no nope nah ok okay hm hmm mm uh um oh ah right sure thanks thank you nice what bye hi hello stop'.split(' '))
const PRESSED_MS = 15_000
const MISSES_ALOUD = 3 // then an unclear answer is only noted on the screen
const COMES_BACK = 'voice comes back after a restart'
const HAD_ITS_START = 'voice had its start with the app' // forgotten when the app ends
const ASKS_TO_READ = /\bread\b|\bwhat (does|did) (it|that) say\b|\bwhat('s| is) (in )?(it|that|the (text|prompt|message))\b/i
export const PREVIEW = 'send' // the question before a message goes to a company

export interface VoiceState {
  phase: 'off' | 'starting' | 'on'
  name: string
  learned: boolean // whether the app knows the user's voice
  hearing: boolean
  asking: boolean // whether a question waits for an answer
  reading: boolean // the text of a prompt, before the user answers
  open: boolean // whether a message is accepted without the name
  note: string
  problem: string | null
  lesson: { of: 'voice' | 'name'; done: number; problem: string | null } | null
  nameNeeded: boolean
  saying: Saying | null
  /** The last thing that was said to the app but not understood. */
  missed: { id: number; say: string } | null
}

/** What the chat does when it is told to by voice. */
export interface ChatSide {
  busy: boolean
  /** She waits for the user, so what they say now is for her. */
  waits?: boolean
  /** With what the other speech model understood, if that differs. */
  send: (text: string, other?: string | null) => void
  stop: () => void
  preview: (allowed: boolean) => void
}

interface Question {
  id: string
  aloud: string
  inFull?: string | null // read only if the user asks for it
}

const words = (text: string) => text.toLowerCase().match(/[a-z0-9']+/g) ?? []

const OPEN_END = new Set('the a an of and or but so my your our their its if when because uh um to with from into than'.split(' '))

// A longer sentence rarely ends with these, such as "once we start using prompts there is no".
const WEAK_END = new Set('i we he she they is are was were no any have want use build like about'.split(' '))

/** Whether a sentence stops in the middle, such as "when you show me the". */
export function isUnfinished(text: string): boolean {
  const said = words(text)
  if (/\?\s*$/.test(text)) return false
  return OPEN_END.has(said.at(-1) ?? '') || (said.length === 2 && said[0] === 'so')
}

/** How long to wait for the rest of a sentence, 0 if it is complete. */
export function waitsFor(text: string, ended = true): number {
  if (isUnfinished(text)) return HOLD_MS
  const said = words(text)
  if (said.length < 3 || /\?\s*$/.test(text)) return 0
  return !ended || (said.length > 3 && WEAK_END.has(said.at(-1) as string)) ? MAYBE_MS : 0
}

/** Sentences, so that a long text begins to sound soon. Short ones stay together. */
export function inParts(text: string): string[] {
  const parts: string[] = []
  for (const sentence of text.match(/.+?(?:[.!?;](?=\s)|$)\s*/gs) ?? []) {
    const last = parts.length - 1
    if (last >= 0 && (parts[last] as string).length < 80) parts[last] += sentence
    else parts.push(sentence)
  }
  return parts.map((part) => part.trim()).filter(Boolean)
}

/** One or two words that may have been the name. */
export function isCall(text: string): boolean {
  const said = words(text)
  return said.length > 0 && said.length <= 2 && !said.some((word) => TALK.has(word))
}

/** At least three words, most of them the same: the start may be the misunderstood name. */
export function isSame(one: string, other: string): boolean {
  const [a, b] = [words(one), words(other)]
  if (Math.min(a.length, b.length) < 3) return false
  const left = [...b]
  const shared = a.filter((word) => {
    const at = left.indexOf(word)
    if (at >= 0) left.splice(at, 1)
    return at >= 0
  })
  return shared.length >= 2 && shared.length / Math.max(a.length, b.length) >= 0.6
}

const withoutEnd = (text: string) => text.replace(/[.,…\s]+$/, '')

interface Said {
  text: string
  other: string | null
}
/** Two pieces of what was said, each as both speech models understood it. */
const joined = (a: Said, b: Said): Said => ({
  text: `${a.text} ${b.text}`,
  other: a.other || b.other ? `${a.other ?? a.text} ${b.other ?? b.text}` : null,
})

/** Decides what happens with what was heard, and what is said when. */
export class VoiceSession {
  private chat: ChatSide | null = null
  private state: VoiceState = {
    phase: 'off', name: '', learned: false, hearing: false, asking: false, reading: false, open: false, note: '',
    problem: null, lesson: null, nameNeeded: true, saying: null, missed: null,
  }
  private readonly listeners = new Set<() => void>()
  private readonly voice: Voice
  private open: Question | null = null
  private attempt = 0 // of reading a question aloud
  private misses = 0
  private askingAgain = false // after an answer that did not count. Another one counts meanwhile
  private inWindow = false // the sentence that is being said began while no name was needed
  private starting = 0
  private pressed = false // the shortcut, so the next message needs neither the name nor the check of the voice
  private talkWhenReady = false
  private sentStart: number | null = null // the sentence that was sent last
  private timer: ReturnType<typeof setTimeout> | undefined
  private readsAnswers = true
  private reply = { muted: true }
  private replies = 0
  private misheard = 0
  private sentAt = -CONTINUES_MS // when something said was sent last
  private held = '' // the beginning of a sentence whose rest is awaited
  private heldOther = '' // as the other speech model understood it
  private holding: ReturnType<typeof setTimeout> | undefined
  private goesOn = false // the sentence that is being said follows that one, or is said while she speaks
  private overHer = false
  private readings = 0
  private alone: ReturnType<typeof playAll> | null = null // reads while voice is off
  private pending: Said | null = null // is sent as soon as the reply before has stopped
  private ignored = { text: '', at: -REPEAT_MS } // the last thing said without the name

  constructor(
    private readonly api: Api,
    /** Told how loud the user is, about ten times a second while they speak. */
    private readonly onLevel: (level: number) => void = () => {},
  ) {
    this.voice = new Voice(api, (event) => this.onEvent(event))
  }

  readonly subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => void this.listeners.delete(listener)
  }
  readonly snapshot = () => this.state

  connect(chat: ChatSide): void {
    this.chat = chat
    if (this.pending === null || chat.busy) return
    const { text, other } = this.pending
    this.pending = null
    chat.send(text, other)
  }

  private set(change: Partial<VoiceState>): void {
    this.state = { ...this.state, ...change }
    this.listeners.forEach((listener) => listener())
  }

  async start(): Promise<void> {
    if (this.state.phase !== 'off') return
    sessionStorage.setItem(HAD_ITS_START, 'yes')
    const start = ++this.starting
    const outdated = () => start !== this.starting
    this.set({ phase: 'starting', problem: null, note: '' })
    try {
      const status = await this.api.voiceStatus()
      if (outdated()) return
      if (!status.installed) return this.stop('The speech models are not installed. Run tools/setup_voice.ps1.')
      this.readsAnswers = status.read_answers
      this.set({ name: status.name, learned: status.learned, nameNeeded: status.name_needed })
      const used = await this.voice.start(status.microphone)
      if (!outdated() && isHeadset(used) && used !== status.microphone) {
        this.set({ note: `Only “${used}” was found. Other sound may be worse while voice is on.` })
      }
    } catch (error) {
      if (outdated()) return
      const refused = error instanceof DOMException && error.name === 'NotAllowedError'
      this.stop(refused ? 'Windows or the app does not allow the microphone.' : 'The microphone could not be used.')
    }
  }

  /** Turns voice on together with the app, if the user chose that. Only once, also when the page is
   *  loaded again or the backend had to be started again: the user may have turned voice off. */
  async startWithApp(): Promise<void> {
    const back = localStorage.getItem(COMES_BACK) !== null
    if (sessionStorage.getItem(HAD_ITS_START) && !back) return
    const start = this.starting
    const status = await this.api.voiceStatus().catch(() => null)
    if (!status || start !== this.starting) return // the page is gone, or the user was faster
    sessionStorage.setItem(HAD_ITS_START, 'yes')
    localStorage.removeItem(COMES_BACK)
    if (!status.at_start && !back) return
    if (status.learned) await this.start()
    else this.set({ problem: 'Voice stayed off, because it does not know your voice yet.' })
  }

  /** Before a restart that the user asked for: voice is on again afterwards if it is on now. */
  comeBack(): void {
    if (this.state.phase !== 'off') localStorage.setItem(COMES_BACK, 'yes')
  }

  stop(problem: string | null = null): void {
    this.starting++
    clearTimeout(this.timer)
    this.voice.stop()
    this.reply.muted = true
    this.pressed = this.talkWhenReady = false
    this.pending = null
    this.set({ phase: 'off', hearing: false, open: false, lesson: null, note: '', saying: null, problem })
  }

  /** After a setting changed that is only read at the start. */
  async restart(): Promise<void> {
    if (this.state.phase === 'off') return
    this.stop()
    await this.start()
  }

  /** After the shortcut, the user just talks. Turns voice on if needed. */
  async talk(): Promise<void> {
    if (this.state.phase !== 'on') {
      this.talkWhenReady = true
      return this.start()
    }
    if (!this.listening()) return
    if (this.question) return this.readOpenQuestion()
    this.interrupt()
    this.voice.beep()
    this.openWindow(PRESSED_MS)
    this.pressed = true
  }

  // Teaching the voice

  learn(of: 'voice' | 'name' = 'voice'): void {
    this.voice.silence()
    this.voice.tell({ type: of === 'voice' ? 'learn' : 'learn_name' })
    this.set({ lesson: { of, done: 0, problem: null } })
  }

  stopLearning(): void {
    this.voice.tell({ type: 'stop_learning' })
    this.set({ lesson: null })
    this.readOpenQuestion()
  }

  async forget(): Promise<void> {
    await this.api.forgetVoice()
    this.set({ learned: false })
  }

  // Reading aloud

  say(text: string): void {
    if (this.listening()) void this.voice.say(text)
  }

  /** Reads a new reply aloud while it is being written, or null if it should not be read. */
  newReply(): Reader | null {
    this.replies++
    this.interrupt() // of the reply before
    if (!this.listening() || !this.readsAnswers) return null
    const reply = { muted: false }
    this.reply = reply
    return new Reader((sentence) => {
      if (!reply.muted) this.say(sentence)
    })
  }

  /** Once the answer was read, the user can go on without the name. */
  async replyEnded(): Promise<void> {
    const reply = this.replies
    await this.voice.quiet()
    if (this.pressed && this.state.open) return // the shortcut was used in the meantime
    if (this.listening() && !this.question && reply === this.replies) this.openWindow(FOLLOW_UP_MS)
  }

  private listening(): boolean {
    return this.state.phase === 'on' && this.state.learned && !this.state.lesson
  }

  /** Leaves out what waits to be read, but goes on with what comes next. */
  hush(): void {
    this.voice.silence()
  }

  /** Ends the reading of this reply. */
  interrupt(): void {
    this.reply.muted = true
    this.voice.silence()
  }

  // Questions

  private get question(): Question | null {
    return this.open
  }

  private set question(question: Question | null) {
    this.open = question
    if (!question) this.stopReading()
    this.set({ asking: question !== null })
  }

  ask(id: string, aloud: string, inFull?: string | null): void {
    if (this.question?.id === id) return
    this.stopReading()
    this.question = { id, aloud, inFull }
    this.misses = 0
    if (inFull) void this.askWithText(this.question)
    else void this.readQuestion(aloud)
  }

  /** The text is only read by itself if the user chose that. */
  private async askWithText(question: Question): Promise<void> {
    const status = await this.api.voiceStatus().catch(() => null)
    if (this.question !== question || this.state.reading) return
    if (status?.read_prompts) await this.readText()
    else await this.readQuestion(question.aloud)
  }

  /** Reads what the open question is about. Works while voice is off too. */
  async readText(): Promise<void> {
    const text = this.question?.inFull
    if (!text) return
    this.stopReading()
    const mine = ++this.readings
    this.set({ reading: true })
    try {
      if (this.listening()) await this.readQuestion(text)
      else {
        this.alone = playAll(inParts(text).map((part) => () => this.api.speak(part, true)))
        await this.alone.over
      }
    } catch {
      this.set({ note: 'It could not be read aloud. The text is on the screen.' })
    } finally {
      if (mine === this.readings) this.set({ reading: false })
    }
  }

  /** The question itself stays open. */
  stopReading(): void {
    if (!this.state.reading) return
    this.readings++
    this.set({ reading: false })
    this.alone?.stop()
    this.alone = null
    this.voice.silence()
  }

  /** The button: it reads, or ends that. Then the short question is asked again, so that a yes counts. */
  toggleReading(): void {
    if (!this.state.reading) return void this.readText()
    this.stopReading()
    this.readOpenQuestion()
  }

  /** It was answered with a click. */
  settled(id: string): void {
    if (this.question?.id === id) this.dropQuestion()
  }

  /** Whatever was asked is no longer open. */
  dropQuestion(): void {
    if (!this.question) return
    this.question = null
    this.voice.tell({ type: 'no_question' })
    this.voice.silence()
  }

  /** After something kept it from being read. */
  private readOpenQuestion(): void {
    if (this.question) void this.readQuestion(this.question.aloud)
  }

  /** An answer only counts after the question was heard completely. */
  private async readQuestion(aloud: string): Promise<void> {
    const question = this.question
    if (!question || !this.listening()) return
    const attempt = ++this.attempt
    this.askingAgain = false
    this.closeWindow()
    this.voice.tell({ type: 'no_question' })
    this.voice.silence()
    const heard = (await Promise.all(inParts(aloud).map((part) => this.voice.say(part)))).every(Boolean)
    if (attempt !== this.attempt || this.question !== question) return
    if (heard) this.voice.tell({ type: 'question', id: question.id })
    else this.set({ note: 'The question could not be read aloud. Please answer it on the screen.' })
  }

  /** The question was heard already, so it stays open, and whoever answers at once is not ignored. */
  private async askAgain(aloud: string): Promise<void> {
    const attempt = ++this.attempt
    this.askingAgain = true
    this.voice.silence()
    await this.voice.say(aloud)
    if (attempt === this.attempt) this.askingAgain = false
  }

  // Listening

  private openWindow(time = CALLED_MS): void {
    clearTimeout(this.timer)
    this.pressed = false
    this.timer = setTimeout(() => this.set({ open: false }), time)
    this.set({ open: true })
  }

  private closeWindow(): void {
    clearTimeout(this.timer)
    this.inWindow = this.pressed = false
    this.set({ open: false })
  }

  private miss(say: string): void {
    this.set({ note: say, missed: { id: ++this.misheard, say } })
  }

  private onEvent(event: VoiceEvent): void {
    if (event.type === 'level') {
      if (this.state.hearing) this.onLevel(event.level)
    } else if (event.type === 'saying') this.set({ saying: event.now })
    else if (event.type === 'ready') {
      this.set({ phase: 'on', learned: event.learned })
      if (this.talkWhenReady) {
        this.talkWhenReady = false
        void this.talk()
      } else this.readOpenQuestion()
    } else if (event.type === 'speaking') {
      if (event.on) {
        this.inWindow = this.state.open // it may last longer than the window
        this.goesOn = Date.now() - this.sentAt < CONTINUES_MS
        this.overHer = this.state.saying !== null
      }
      this.set({ hearing: event.on })
    } else if (event.type === 'lesson') {
      if (event.learned) {
        this.set({ learned: true })
        this.learn('name') // right after it, with the same microphone
      } else if (this.state.lesson) this.set({ lesson: { of: 'voice', done: event.done, problem: event.problem } })
    } else if (event.type === 'name_lesson') {
      if (event.over) {
        const hard = `“${this.state.name}” is hard to understand with this microphone. Use the shortcut instead.`
        this.set({ lesson: null, note: event.learned ? 'I know your voice and how you say my name now.' : hard })
        this.readOpenQuestion()
      } else if (this.state.lesson) this.set({ lesson: { of: 'name', done: event.done, problem: event.problem } })
    } else if (event.type === 'problem') this.stop(event.message)
    else if (this.listening()) this.onHeard(event)
  }

  private onHeard(heard: Heard): void {
    const { chat, question } = this
    const said = `“${heard.text}”`
    if (heard.stop) {
      this.release()
      this.closeWindow()
      this.interrupt()
      this.question = null
      this.voice.tell({ type: 'no_question' })
      if (question?.id === PREVIEW) chat?.preview(false)
      if (chat?.busy) chat.stop()
      this.set({ note: 'Stopped.' })
    } else if (heard.question && heard.question === question?.id) {
      if (heard.decision) {
        this.question = null
        this.voice.silence()
        this.voice.beep()
        this.set({ note: `${heard.decision === 'decline' ? 'Declined' : 'Allowed'}: ${said}` })
        if (question.id === PREVIEW) chat?.preview(heard.decision === 'allow')
      } else if (question.inFull && ASKS_TO_READ.test(heard.text)) {
        void this.readText()
      } else if (!this.askingAgain) {
        const other = 'That did not sound like your voice, so it did not count.'
        this.miss(heard.unclear === 'voice' ? other : `${said} did not count as an answer.`)
        if (++this.misses <= MISSES_ALOUD && heard.aloud) void this.askAgain(heard.aloud)
      }
    } else this.onMessage(heard)
  }

  /** Ends the reply that is being given. The new one still knows what was said before. */
  private sendInstead(text: string, other: string | null = null): void {
    this.interrupt()
    this.closeWindow()
    this.voice.beep()
    this.sentStart = null
    this.sentAt = Date.now()
    this.goesOn = this.overHer = false
    this.set({ note: `You said: “${text}”` })
    if (this.chat?.busy) {
      const before = this.pending
      this.pending = before ? joined(before, { text, other }) : { text, other }
      this.chat.stop()
    } else this.chat?.send(text, other)
  }

  /** Whoever is ignored says it again. The name alone is so short that it is often misunderstood, so
   *  the second short piece counts as a call, and the same sentence said twice as a message. */
  private repeats(said: string): 'call' | 'sentence' | null {
    const before = this.ignored
    const now = Date.now()
    this.ignored = { text: said, at: now }
    if (now - before.at > REPEAT_MS) return null
    const result = isCall(before.text) && isCall(said) ? 'call' : isSame(before.text, said) ? 'sentence' : null
    if (result) this.ignored = { text: '', at: -REPEAT_MS }
    return result
  }

  /** The user goes on after a pause, or talks while she speaks. That needs no name, but it has to be
   *  their voice, and more than a "yeah" if it interrupts her. `again`: a name in it belongs to the
   *  piece before, which was sent already. */
  private cutsIn(heard: Heard, said: string, again: boolean): boolean {
    if (!heard.own || (heard.message !== null && !again) || heard.question || this.question) return false
    if (words(said).every((word) => TALK.has(word))) return false // "yeah, thanks"
    return ((this.goesOn || !!this.chat?.waits) && !!this.chat?.busy) || (this.overHer && words(said).length >= 3)
  }

  private onMessage(heard: Heard): void {
    const { inWindow } = this
    // The piece before was sent already, so only the rest is new.
    const again = heard.joined !== undefined && heard.joined !== null && heard.joined === this.sentStart
    const said = again ? (heard.alone ?? '') : heard.text
    let other = (again ? heard.alone_other : heard.other) ?? null
    if (said && this.cutsIn(heard, said, again) && (this.chat?.busy || !inWindow)) return this.sendInstead(said, other)
    const repeated = heard.message === null && !inWindow && !heard.question && (heard.maybe || heard.own) ? this.repeats(said) : null
    if (repeated === 'sentence' && !heard.own) return
    let text = (again ? null : heard.message) ?? (inWindow || repeated === 'sentence' ? said : repeated === 'call' ? '' : null)
    if (text === null) {
      // Perhaps it was not meant for the assistant. The user should see why nothing happens.
      if (heard.question) return
      const own = `I heard “${said}”. Say “${this.state.name}” first.`
      // The words of others are not shown.
      const others = 'I heard speech, but it did not sound like your voice, and without my name.'
      this.set({ note: heard.own ? own : others })
      return
    }
    if (text && !heard.own && !(this.pressed && this.inWindow)) {
      if (heard.message) {
        const hint = 'If it was you, teach it your voice again with this microphone.'
        this.miss(`That did not sound like your voice, so it was ignored. ${hint}`)
      }
      return
    }
    const before = this.release()
    if (before.text && text) ({ text, other } = joined(before, { text, other }))
    this.voice.silence()
    if (this.question) this.readOpenQuestion()
    else if (!text) {
      this.voice.beep()
      this.openWindow()
    } else if (this.chat?.busy && this.chat.waits) this.sendInstead(text, other)
    else if (this.chat?.busy) this.say('I am still working on it. Say stop if you want something else.')
    else if (heard.more || waitsFor(text, heard.ended)) this.hold(text, other, waitsFor(text, heard.ended) || MAYBE_MS)
    else {
      this.sentStart = heard.start ?? null
      this.sentAt = Date.now()
      this.closeWindow()
      this.voice.beep()
      this.set({ note: `You said: “${text}”` })
      this.chat?.send(text, other)
    }
  }

  /** The user is thinking, or talks already. The rest needs no name; without one, what was said is
   *  sent as it is. */
  private hold(text: string, other: string | null, patience: number): void {
    this.held = text
    this.heldOther = other ?? ''
    const since = Date.now()
    this.openWindow(LONGEST_HOLD_MS)
    if (this.state.hearing) this.inWindow = true // the rest began before the window opened
    this.set({ note: `Go on: “${text}…”` })
    const wait = (time: number, talked = this.state.hearing) => {
      this.holding = setTimeout(() => {
        if (this.state.hearing && Date.now() - since < LONGEST_HOLD_MS) return wait(300, true) // the rest is being said
        if (talked) return wait(UNDERSTAND_MS, false)
        this.release()
        this.closeWindow()
        if (words(text).length < 3 || !this.listening()) return this.openWindow(FOLLOW_UP_MS) // only a "so"
        this.sentAt = Date.now()
        this.voice.beep()
        this.set({ note: `You said: “${text}”` })
        if (!this.chat?.busy) this.chat?.send(text, other)
      }, time)
    }
    wait(patience)
  }

  private release(): { text: string; other: string | null } {
    clearTimeout(this.holding)
    const before = { text: withoutEnd(this.held), other: withoutEnd(this.heldOther) || null }
    this.held = this.heldOther = ''
    return before
  }
}
