import { plainWords } from './words'
import type { Going } from '../api'
import { PERMISSION, type Area, type Ask, type LunaState, type Moment } from '../luna'

export type Mode =
  | 'off' | 'starting' | 'ready' | 'open' | 'hearing' | 'unclear' | 'thinking' | 'speaking' | 'acting'
  | 'asking' | 'done' | 'problem' | 'stopped'

export interface View {
  mode: Mode
  say: string
  stop: boolean // whether there is something to stop
  /** Where she works, or null while she is at home. */
  area: Area | null
  /** What she points at, with a frame around it. */
  frame?: Area
  /** A place on the screen she is busy on. She stays on that screen until her answer is over. */
  busyAt: [number, number] | null
  /** Where the user sent her, to rest there: a screen, or something on it. */
  sent: { id: string; area: Area | null; to: Going } | null
  /** Rises with every click she makes, for the burst. */
  clicks: number
  ask: Ask | null
}

const LINGER_MS = 1100 // at a place after the step, so that the click can be seen
const POINTS_MS = 5000 // at least, and this long after she has finished speaking about it
const PAUSE_MS = 600 // between two sentences she is still speaking
const QUESTION_MS = 2500
const STALE_MS = 20_000
const SPOKEN = 320 // letters of a sentence
const LASTS: Record<Moment['mode'], number> = { done: 2200, stopped: 1600, problem: 6000, unclear: 4500 }
const CLICKS = new Set(['click', 'click_at', 'press_keys'])
const LOOKING = new Set(['read_window', 'look_at_window', 'look_at_screen', 'scroll', 'read_page'])
const POINT = 'show_on_screen'
/** She was sent somewhere. The step has the area of that screen, or of what she goes to. */
const MOVES = 'move_yourself'
export const GUIDE = 'guide_step' // points, and waits for the user's click

const STAYS_HOME = new Set<Mode>(['asking', 'problem', 'stopped', 'off', 'starting'])

const short = (text: string, most: number) => (text.length > most ? `${text.slice(0, most - 1).trimEnd()}…` : text)

const middle = ([left, top, right, bottom]: Area): [number, number] => [Math.round((left + right) / 2), Math.round((top + bottom) / 2)]

/** Whether the middle of the first area is in the second one. */
const lies = (inner: Area | null, [left, top, right, bottom]: Area) => {
  if (!inner) return false
  const [x, y] = [(inner[0] + inner[2]) / 2, (inner[1] + inner[3]) / 2]
  return x >= left && x <= right && y >= top && y <= bottom
}

/** The sentence that is being written. */
const lastSentence = (text: string) => {
  const lines = text.replace(/[*_`#|]/g, '').trim()
  return short(lines.split(/(?<=[.!?])\s+|\n+/).pop() ?? '', 160)
}

/** Turns what the app knows into the one thing she shows now. Some of it has to stay visible for a
 *  moment after it is over, so this keeps track of the time. */
export class Director {
  private state: LunaState | null = null
  private moment: { shown: Moment; came: number; until: number | null } | null = null
  private seen: number | null = null
  private lingering: { area: Area; say: string; until: number } | null = null
  /** Where she worked last. She stays there while she thinks about the next step, instead of flying
   *  home and back every time. */
  private worksAt: Area | null = null
  private sent: View['sent'] = null
  private clicks = 0
  private pointing: { area: Area; until: number } | null = null
  private spokeAt = -Infinity
  private spoke = ''
  private busySince = 0

  update(next: LunaState, now: number): void {
    const before = this.state
    this.state = next
    const id = next.moment?.id ?? 0
    // What happened before her window was open is over.
    if (next.moment && before && id !== this.seen) this.moment = { shown: next.moment, came: now, until: null }
    this.seen = id
    if (next.phase !== 'idle' && (!before || before.phase === 'idle')) {
      this.busySince = now
      this.moment = null
      this.lingering = null
      this.worksAt = null
      this.pointing = null
    }
    const [was, step] = [before?.step, next.step]
    if (step?.tool === MOVES) {
      if ((step.area || step.to) && step.state === 'done' && before && this.sent?.id !== step.id) {
        this.sent = { id: step.id, area: step.area ?? null, to: step.to ?? {} }
        this.worksAt = this.lingering = this.pointing = null
      }
      this.speaks(before, next, now)
      return
    }
    if (step?.tool === POINT) {
      if (step.area && step.state === 'done' && !(was?.id === step.id && was.state === 'done')) {
        this.pointing = { area: step.area, until: now + POINTS_MS }
      }
    } else if (step?.tool === GUIDE) {
      this.pointing = step.area && step.state === 'running' ? { area: step.area, until: now + POINTS_MS } : null
    } else if (step?.state === 'running' && step.id !== was?.id) this.pointing = null
    if (this.pointing && [before, next].some((s) => s && (s.phase !== 'idle' || s.saying))) this.pointing.until = now + POINTS_MS
    // For looking at a window she need not leave a place in it.
    if (step?.area && step.state === 'running' && !(LOOKING.has(step.tool) && lies(this.worksAt, step.area))) {
      this.worksAt = step.area
    } else if (step?.area && step.state !== 'running' && was?.id === step.id && !LOOKING.has(step.tool)) {
      this.worksAt = step.area // a window that was moved
    }
    if (step?.area && was?.id === step.id && was.state === 'running' && step.state !== 'running') {
      this.lingering = { area: this.worksAt ?? step.area, say: step.summary, until: now + LINGER_MS }
      if (CLICKS.has(step.tool) && step.state === 'done') this.clicks++
    }
    this.speaks(before, next, now)
  }

  private speaks(before: LunaState | null, next: LunaState, now: number): void {
    if (next.saying) this.spoke = plainWords(next.saying.text).join(' ')
    else if (before?.saying) this.spokeAt = now
    if (next.moment?.mode === 'stopped') this.spokeAt = -Infinity
  }

  view(now: number): View {
    const view = { ...this.usual(now), sent: this.sent }
    const busy = this.state && (this.state.phase !== 'idle' || this.state.saying || now - this.spokeAt < PAUSE_MS)
    if (busy && this.worksAt) view.busyAt = middle(this.worksAt)
    if (this.state?.phase !== 'idle' && this.pointing) this.pointing.until = now + POINTS_MS
    if (!this.pointing || now > this.pointing.until || STAYS_HOME.has(view.mode)) return view
    return { ...view, area: this.pointing.area, frame: this.pointing.area }
  }

  private usual(now: number): View {
    const s = this.state
    const show = (mode: Mode, say = '', more: Partial<View> = {}): View => ({
      mode, say, stop: false, area: null, busyAt: null, sent: null, clicks: this.clicks, ask: null, ...more,
    })
    if (!s) return show('starting')
    if (s.backend === 'failed') return show('problem', 'I cannot start. Click me and open the window.')
    if (s.ask) return show('asking', '', { ask: s.ask })
    if (this.moment?.shown.mode === 'stopped') {
      const stopped = this.passing(now)
      if (stopped) return show('stopped', stopped.say)
    }
    if (s.permission) return show('asking', PERMISSION, { stop: s.phase !== 'idle' })
    const working = s.phase === 'tool' && s.step?.state === 'running' ? s.step : null
    if (working?.tool === GUIDE && !s.saying && !s.hearing) return show('open', working.summary, { stop: true })
    if (working && working.tool !== GUIDE) return show('acting', working.summary, { stop: true, area: this.worksAt })
    if (this.lingering && now < this.lingering.until) {
      return show('acting', this.lingering.say, { stop: s.phase !== 'idle', area: this.lingering.area })
    }
    if (s.voice === 'on' && s.hearing) return show('hearing')
    const by = s.writer ? ` · ${s.writer}` : ''
    if (s.saying || now - this.spokeAt < PAUSE_MS) {
      return show('speaking', short(this.spoke, SPOKEN) + by, { stop: true })
    }
    if (s.phase !== 'idle') {
      if (s.phase === 'writing' && s.writing.trim()) return show('speaking', lastSentence(s.writing) + by, { stop: true })
      const time = now - this.busySince
      const more = { stop: true, area: this.worksAt }
      if (time < QUESTION_MS && s.question) return show('thinking', `“${short(s.question, 90)}”`, more)
      return show('thinking', `Thinking · ${Math.max(1, Math.round(time / 1000))} s`, more)
    }
    const moment = this.passing(now)
    if (moment) return show(moment.mode, moment.say)
    if (s.backend === 'starting') return show('starting', 'Waking up… not ready yet')
    if (s.voice === 'starting') return show('starting', 'Turning on the microphone…')
    if (s.voice === 'off') return show('off')
    if (!s.learned) return show('unclear', 'Open my window first, so I can learn your voice.')
    if (s.open) return show('open', 'Go on. No need for my name.')
    return show('ready')
  }

  /** Counts from when it is first visible, because she may still be speaking. */
  private passing(now: number): Moment | null {
    const moment = this.moment
    if (!moment) return null
    if (moment.until === null && now - moment.came < STALE_MS) moment.until = now + LASTS[moment.shown.mode]
    if (moment.until !== null && now < moment.until) return moment.shown
    this.moment = null
    return null
  }
}

/** Next to what she points at, so that it stays visible: on its right, or on its left. */
export function spotBeside([left, top, right, bottom]: Area, scale: number, screen: { x: number; width: number }): [number, number] {
  const away = 120 * scale
  const fits = right + 2 * away < screen.x + screen.width
  return [fits ? right + away : Math.max(left - away, screen.x + away / 2), (top + bottom) / 2]
}

/** Beside what she works on, for the look with a face: she would cover it. Beside a control or a window, and
 *  in the corner of a window that leaves no room. */
export function spotNear([left, top, right, bottom]: Area, scale: number, screen: { x: number; y: number; width: number; height: number }): [number, number] {
  const middle: [number, number] = [(left + right) / 2, (top + bottom) / 2]
  const [end, floor] = [screen.x + screen.width, screen.y + screen.height]
  // On another screen: there first, and then beside it.
  if (middle[0] < screen.x || middle[0] >= end || middle[1] < screen.y || middle[1] >= floor) return middle
  const [half, away] = [58 * scale, 68 * scale]
  const window = bottom - top > 160 * scale
  const y = Math.min(Math.max(window ? top + 40 * scale : middle[1], screen.y + half), floor - half)
  const sides = [right + away, left - away]
  if (!window) sides.reverse()
  const free = sides.find((x) => x - half >= screen.x && x + half <= end)
  return free === undefined ? [Math.min(right, end) - 80 * scale, Math.min(bottom, floor) - 90 * scale] : [free, y]
}

/** The point in an area where she sits, on the screen: on a control, or on the title bar of a window. */
export function spotIn([left, top, right, bottom]: Area, scale: number): [number, number] {
  const middle = (left + right) / 2
  if (bottom - top > 160 * scale) return [middle, top + 18 * scale]
  // On something wide, such as a text field, she sits at its end and covers no text.
  const wide = right - left > 260 * scale
  return [wide ? right - 26 * scale : middle, (top + bottom) / 2]
}
