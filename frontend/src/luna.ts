import { showLuna, type Metrics, type Watching } from './backend'
import type { Going } from './api'
import type { Board } from './board'

/** Left, top, right, bottom on the screen, in real pixels. */
export type Area = [number, number, number, number]

export interface Step {
  id: string
  tool: string
  summary: string
  state: string
  area?: Area
  to?: Going
}

export interface Ask {
  id: string
  title: string
  detail: string
  more?: string // everything else about it, shown after a click
  yes: string
  no?: string // if it is not a plain no. Empty: there is nothing to choose
  aloud: boolean // whether it can be answered by voice
  readable?: boolean // it has a text that can be read aloud
  reading?: boolean // which is happening now
}

export interface Usage {
  chatgpt: number | null // percent of the plan
  claude: number | null
  cpu: number
  ram: number
  vram: number | null
  disk: number
  down: number // megabits per second
  up: number
}

/** What is being said, how loud each 1/20 of a second of it is, and after how many seconds it can be
 *  heard: wireless headphones are late. */
export interface Saying { text: string; loudness: number[]; late?: number }

/** Something that is shown for a moment. */
export interface Moment {
  id: number
  mode: 'done' | 'stopped' | 'problem' | 'unclear'
  say: string
}

/** Shown for a few seconds at the edge of the screen, whatever else she shows. */
export interface Toast { id: number; text: string }

/** Everything the main window knows that Luna's own window shows. */
export interface LunaState {
  backend: 'starting' | 'ready' | 'failed'
  phase: 'idle' | 'waiting' | 'thinking' | 'writing' | 'approval' | 'tool'
  writer: string | null // ChatGPT or Claude
  question: string
  writing: string // the end of the reply so far
  voice: 'off' | 'starting' | 'on'
  learned: boolean
  hearing: boolean
  open: boolean
  saying: Saying | null
  step: Step | null
  ask: Ask | null
  moment: Moment | null
  toast: Toast | null
  outline: number // around the letters of her words, in pixels
  look: Look
  usage: Usage | null
  permission: boolean // Windows asks something that only the user can answer
  board: Board | null // only in Developer mode
  watching: Watching | null // the sign for watch mode, always in sight
  hidden: boolean // the user wants to see nothing of her but that sign
  roams: boolean // floats around when there is nothing to do
  aware: boolean // and remarks on what is in front, with Claude
  thought: Thought | null
}

export interface Thought { id: number; mood: string; words: string }

/** How she is drawn. The wave was first. */
export const LOOKS = { wave: 'Wave', face: 'Face' }
export type Look = keyof typeof LOOKS

/** Shown and said. Not which answer to give: that is for the user to judge. */
export const PERMISSION = 'Windows is asking for your permission. Only you can answer that.'

const OUTLINE = 'outline of the words of luna'
export const [THINNEST, USUAL, THICKEST] = [2, 4, 6]

function outline(): number {
  const saved = Number(localStorage.getItem(OUTLINE))
  return saved >= THINNEST && saved <= THICKEST ? saved : USUAL
}

const LOOK = 'look of luna'
const look = (): Look => (localStorage.getItem(LOOK) === 'face' ? 'face' : 'wave')

const ROAMS = 'luna moves around'
const AWARE = 'luna remarks'

export const START: LunaState = {
  backend: 'starting', phase: 'idle', writer: null, question: '', writing: '', voice: 'off', learned: false,
  hearing: false, open: false, saying: null, step: null, ask: null, moment: null, toast: null, outline: outline(), look: look(), usage: null, permission: false, board: null,
  watching: null, hidden: false,
  roams: localStorage.getItem(ROAMS) !== 'no', aware: localStorage.getItem(AWARE) === 'yes', thought: null,
}

export type Command =
  | { type: 'hello' } // Luna's window was opened and knows nothing yet
  | { type: 'answer'; id: string; yes: boolean }
  | { type: 'stop' }
  | { type: 'read'; id: string } // the text of the question aloud, or end that
  | { type: 'voice' } // on or off
  | { type: 'talk' }
  | { type: 'full'; show: boolean } // the whole answer in Developer mode
  | { type: 'watch'; pause: boolean } // for ten minutes, or go on
  | { type: 'usage' } // open the page with all of it
  | { type: 'idle' } // she has nothing to do, and may remark on something

type FromMain = { type: 'state'; state: LunaState } | { type: 'level'; level: number }

const NAME = 'luna'

/** The main window's end. Luna's window only shows what it is told, and passes clicks on. */
export class LunaLink {
  private readonly channel = typeof BroadcastChannel === 'undefined' ? null : new BroadcastChannel(NAME)
  private readonly handlers = new Set<(command: Command) => unknown>()
  private state = START
  private moments = 0
  private knows = false // stays so in Luna's own window, which must not answer itself

  constructor() {
    this.channel?.addEventListener('message', ({ data }: MessageEvent<Command>) => {
      if (data.type === 'hello') {
        if (this.knows) this.send({ type: 'state', state: this.state })
      } else this.handlers.forEach((handle) => handle(data))
    })
  }

  private send(message: FromMain): void {
    this.channel?.postMessage(message)
  }

  tell(change: Partial<LunaState>): void {
    this.knows = true
    this.state = { ...this.state, ...change }
    this.send({ type: 'state', state: this.state })
  }

  moment(mode: Moment['mode'], say: string): void {
    this.tell({ moment: { id: ++this.moments, mode, say } })
  }

  get outline(): number {
    return this.state.outline
  }

  set outline(outline: number) {
    localStorage.setItem(OUTLINE, String(outline))
    this.tell({ outline })
  }

  get look(): Look {
    return this.state.look
  }

  set look(look: Look) {
    localStorage.setItem(LOOK, look)
    this.tell({ look })
  }

  get roams(): boolean {
    return this.state.roams
  }

  set roams(roams: boolean) {
    localStorage.setItem(ROAMS, roams ? 'yes' : 'no')
    this.tell({ roams })
  }

  get aware(): boolean {
    return this.state.aware
  }

  set aware(aware: boolean) {
    localStorage.setItem(AWARE, aware ? 'yes' : 'no')
    this.tell({ aware })
  }

  think(mood: string, words: string): void {
    this.tell({ thought: { id: ++this.moments, mood, words } })
  }

  /** The sign for watch mode stays in sight, also if the user has hidden her. */
  show(change: { hidden?: boolean; watching?: Watching | null }): void {
    if (Object.entries(change).every(([key, value]) => JSON.stringify(this.state[key as keyof LunaState]) === JSON.stringify(value))) return
    this.tell(change)
    showLuna(!this.state.hidden || this.state.watching !== null)
  }

  toast(text: string): Toast {
    const toast = { id: ++this.moments, text }
    this.tell({ toast })
    return toast
  }

  level(level: number): void {
    this.send({ type: 'level', level })
  }

  onCommand(handle: (command: Command) => unknown): () => void {
    this.handlers.add(handle)
    return () => void this.handlers.delete(handle)
  }
}

export const luna = new LunaLink()

/** The end in Luna's window. */
export function follow(onState: (state: LunaState) => void, onLevel: (level: number) => void) {
  const channel = new BroadcastChannel(NAME)
  channel.onmessage = ({ data }: MessageEvent<FromMain>) => {
    if (data.type === 'state') onState(data.state)
    else if (data.type === 'level') onLevel(data.level)
  }
  const send = (command: Command) => channel.postMessage(command)
  send({ type: 'hello' })
  return { send, close: () => channel.close() }
}

const planUse = (allowance: Metrics['cloud']['allowance']) => {
  const used = Object.values(allowance ?? {}).map((window) => window.used_percent)
  return used.length ? Math.round(Math.max(...used)) : null
}

export function usageOf(metrics: Metrics): Usage {
  const share = (part: number, all: number) => Math.round((100 * part) / Math.max(all, 1))
  return {
    chatgpt: planUse(metrics.chatgpt.allowance),
    claude: planUse(metrics.cloud.allowance),
    cpu: Math.round(metrics.cpu_percent),
    ram: share(metrics.ram_used_mb, metrics.ram_total_mb),
    vram: metrics.gpu && share(metrics.gpu.vram_used_mb, metrics.gpu.vram_total_mb),
    disk: Math.round(metrics.disk_percent ?? 0),
    down: Math.round(metrics.net?.down_mbit ?? 0),
    up: Math.round(metrics.net?.up_mbit ?? 0),
  }
}
