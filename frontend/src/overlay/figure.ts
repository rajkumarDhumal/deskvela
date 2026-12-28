import type { Mode } from './director'
import type { Mood } from './mood'

export type Colour = [number, number, number]

export const TURN = 2 * Math.PI
// What is drawn around her. Always the same size: making a new picture would interrupt a flight.
const PAPER = { width: 720, height: 480 }
const STEP = 1 / 240 // of the springs, so that they do not depend on the speed of the screen

export interface Spot { x: number; y: number }

/** What a look needs for one picture. */
export interface Frame {
  dt: number
  share: number // of the way from what was shown to what is wanted
  still: boolean
  colour: string
  pace: number
  width: number
  height: number
  talking: boolean // you or she
}
interface Drop extends Spot { vx: number; vy: number; age: number; life: number; size: number; colour: string }

export interface Pose extends Spot {
  mode: Mode
  travelling: boolean // small, on her way or at work
  clicks: number
  mood?: Mood | null // of what she is saying
  target?: Spot | null // what she works on
  points?: boolean // shows the user something there, instead of working on it
  held?: boolean // by the mouse
  drifts?: boolean // wanders with nothing to do, slowly and as herself
  gaze?: Spot | null // what her eyes follow
  dozes?: boolean // stays in her place with nothing to do, with closed eyes
}

export const mix = (a: number, b: number, share: number) => a + (b - a) * share
export const between = (low: number, value: number, high: number) => Math.max(low, Math.min(high, value))

/** What every look of Luna has in common: how she flies, and the drops, ripples and trail around her. */
export abstract class Figure {
  /** Her colour now, which everything around her takes over. */
  protected abstract tone(): Colour
  /** How large she wants to be now. */
  protected abstract extent(): readonly [number, number]
  /** She has just clicked on something. */
  protected abstract clicked(): void
  /** Draws her body. What it changes on the paper is put back afterwards. */
  protected abstract paint(g: CanvasRenderingContext2D, frame: Frame): void

  protected pose: Pose = { mode: 'starting', x: 0, y: 0, travelling: false, clicks: 0 }
  protected readonly body
  protected loud = 0
  protected time = 0
  protected age = 0
  protected drops: Drop[] = []
  private last = 0
  private request = 0
  private placed = false
  protected readonly still: MediaQueryList
  protected readonly room = PAPER

  constructor(
    start: readonly [number, number],
    protected colour: Colour,
    private readonly happy: string, // colour of the burst when something worked
    protected readonly canvas: HTMLCanvasElement,
    private readonly level: () => number,
    /** Told how far she still is from where she belongs. */
    private readonly onMove: (x: number, y: number) => void = () => {},
  ) {
    this.body = { x: 0, y: 0, w: start[0], h: start[1], vx: 0, vy: 0, vw: 0, vh: 0 }
    this.still = matchMedia('(prefers-reduced-motion: reduce)')
    this.still.addEventListener('change', this.wake)
  }

  readonly wake = () => {
    if (!this.request) this.request = requestAnimationFrame(this.loop)
  }

  stop(): void {
    cancelAnimationFrame(this.request)
    this.request = 0
    this.still.removeEventListener('change', this.wake)
  }

  show(pose: Pose): void {
    const before = this.pose
    this.pose = pose
    if (!this.placed) {
      this.placed = true
      Object.assign(this.body, { x: pose.x, y: pose.y })
    }
    const lively = !this.still.matches
    if (pose.mode !== before.mode) {
      this.age = 0
      if (pose.mode === 'done' && lively) this.burst(this.body, 26, this.happy, 150)
    }
    if (pose.clicks !== before.clicks && lively) this.clicked()
    this.wake()
  }

  /** Without a flight: after a change of screen, or while the user drags her. */
  jump(x: number, y: number): void {
    Object.assign(this.body, { x, y, vx: 0, vy: 0 })
  }

  /** Before she moves. */
  protected before?(dt: number, still: boolean): void

  /** Where she is on a flight along a path, or null when she is only drawn to a place. */
  protected led?(dt: number): Spot | null

  /** Goes out of sight at a point beside the screen, and tells when she is there. Returns how to call her back. */
  leave?(to: Spot, gone: () => void): () => void

  /** Comes in from there. */
  enter?(from: Spot): void

  /** Where she is drawn to now. */
  protected aim(): Spot {
    return this.pose
  }

  /** Something around her still moves. */
  protected busy(): boolean {
    return this.drops.length > 0
  }

  protected burst({ x, y }: Spot, count: number, colour: string, speed: number): void {
    for (let i = 0; i < count; i++) {
      const way = (i / count) * TURN
      const v = speed * (0.45 + Math.random() * 0.75)
      this.drops.push({
        x, y, vx: Math.cos(way) * v, vy: Math.sin(way) * v, age: 0, life: 0.5 + Math.random() * 0.4,
        size: 1 + Math.random() * 1.6, colour,
      })
    }
  }

  private readonly loop = (now: number) => {
    this.request = 0
    const { mode, x, y } = this.pose
    const { body } = this
    const rests = Math.hypot(body.x - x, body.y - y) < 0.5 && Math.hypot(body.vx, body.vy) < 1
      && !this.busy()
    const passed = now - this.last
    // In flight every picture that the screen can show, otherwise about 70 a second. Half of that while
    // she rests, because she is always there.
    const pause = !rests ? 0 : mode === 'ready' || mode === 'off' ? 26 : 10
    if (passed >= pause) {
      this.last = now
      this.draw(Math.min(0.05, passed / 1000))
    }
    const settled = rests && this.age > 1.2 && Math.abs(body.w - this.extent()[0]) < 0.5
    if (this.still.matches || (settled && mode === 'stopped')) return // a still picture
    this.wake()
  }

  private move(dt: number, still: boolean): void {
    const { body, pose } = this
    const [width, height] = this.extent()
    const aim = { ...this.aim() }
    if (still) {
      Object.assign(body, { x: pose.x, y: pose.y, w: width, h: height, vx: 0, vy: 0, vw: 0, vh: 0 })
      return
    }
    const spring = (at: 'x' | 'y' | 'w' | 'h', speed: 'vx' | 'vy' | 'vw' | 'vh', to: number, pull: number, brake: number, part: number) => {
      body[speed] += ((to - body[at]) * pull - body[speed] * brake) * part
      body[at] += body[speed] * part
    }
    const led = this.led?.(dt)
    if (led && dt > 0) Object.assign(body, { vx: (led.x - body.x) / dt, vy: (led.y - body.y) / dt, x: led.x, y: led.y })
    for (let left = dt; left > 1e-6; left -= STEP) {
      const part = Math.min(STEP, left)
      if (!led) {
        spring('x', 'vx', aim.x, 62, 12.5, part)
        spring('y', 'vy', aim.y, 105, 16, part)
      }
      spring('w', 'vw', width, 190, 19, part)
      spring('h', 'vh', height, 190, 19, part)
    }
  }

  /** Moves with her, because a large transparent picture costs graphics power. */
  private paper(): CanvasRenderingContext2D | null {
    const { canvas, body } = this
    const { width, height } = this.room
    const left = Math.round(body.x - width / 2)
    const top = Math.round(body.y - height / 2)
    const ratio = Math.min(2, devicePixelRatio || 1)
    const [across, down] = [Math.round(width * ratio), Math.round(height * ratio)]
    if (canvas.width !== across || canvas.height !== down) {
      canvas.width = across
      canvas.height = down
      canvas.style.width = `${width}px`
      canvas.style.height = `${height}px`
    }
    canvas.style.transform = `translate(${left}px, ${top}px)`
    const g = canvas.getContext('2d')
    g?.setTransform(ratio, 0, 0, ratio, -left * ratio, -top * ratio)
    g?.clearRect(left, top, width, height)
    return g
  }

  private draw(dt: number): void {
    const { body, pose } = this
    const { mode } = pose
    const still = this.still.matches
    this.time += dt
    this.age += dt
    const talking = mode === 'hearing' || mode === 'speaking'
    const share = still || mode === 'stopped' ? 1 : 1 - Math.exp(-dt * 8)
    const tone = this.tone()
    this.colour = this.colour.map((v, i) => mix(v, tone[i] ?? 0, share)) as Colour
    const loud = talking ? between(0.12, still ? 0.5 : this.level(), 1) : 0
    this.loud += (loud - this.loud) * (still ? 1 : 1 - Math.exp(-dt * 16))
    this.before?.(dt, still)
    this.move(dt, still)
    this.onMove(body.x - pose.x, body.y - pose.y)
    const g = this.paper()
    if (!g) return

    const colour = this.colour.map(Math.round).join(',')
    const pace = Math.hypot(body.vx, body.vy)
    const width = Math.max(20, body.w)
    const height = Math.max(20, body.h)
    g.lineCap = g.lineJoin = 'round'
    g.save()
    this.paint(g, { dt, share, still, colour, pace, width, height, talking })
    g.restore()
    this.drawDrops(g, dt)
  }

  /** 1 beside her, 0 where nothing is drawn any more. */
  protected near({ x, y }: Spot): number {
    return between(0, 1.6 * (1 - Math.hypot(x - this.body.x, y - this.body.y) / (this.room.height / 2)), 1)
  }

  private drawDrops(g: CanvasRenderingContext2D, dt: number): void {
    for (const drop of this.drops) {
      drop.age += dt
      drop.x += drop.vx * dt
      drop.y += drop.vy * dt
      drop.vx *= 0.97
      drop.vy *= 0.97
    }
    this.drops = this.drops.filter((drop) => drop.age < drop.life)
    for (const drop of this.drops) {
      g.fillStyle = `rgba(${drop.colour},${(1 - drop.age / drop.life) * this.near(drop)})`
      g.beginPath()
      g.arc(drop.x, drop.y, drop.size, 0, TURN)
      g.fill()
    }
  }
}
