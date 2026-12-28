import type { Mode } from './director'
import atlasUrl from './face/atlas.webp'
import fxUrl from './face/fx.webp'
import { PIECES, SIGNS } from './face/pieces'
import shellUrl from './face/shell.webp'
import { between, Figure, mix, type Colour, type Frame, type Pose, type Spot } from './figure'
import { lasts, Leg } from './journey'
import { BLUE, Light, rgb, ROOM, ROSE, type Lit } from './light'
import type { Mood } from './mood'
import { BALL, ease, Orb, type Ball } from './orb'

type Part = 'brows' | 'eyes' | 'mouth' | 'sign'
/** Which expression each part comes from ('' shows none), and how the head is held. */
interface Look {
  brows: string
  eyes: string
  mouth: string
  blush: number
  tilt: number
  sign: keyof typeof SIGNS | ''
}

const READY: Look = { brows: 'ready', eyes: 'ready', mouth: 'ready', blush: 0, tilt: 0, sign: '' }
const all = (name: string) => ({ ...READY, brows: name, eyes: name, mouth: name })
const ASLEEP: Look = { ...READY, brows: '', eyes: 'rest', mouth: 'rest' }
const WARM: Look = { ...READY, brows: '', eyes: 'warm', mouth: 'warm', blush: 1 }

const LOOKS: Record<Mode | Mood, Look> = {
  ready: READY,
  off: READY,
  starting: ASLEEP,
  open: READY,
  hearing: { ...all('hearing'), tilt: 0.025 },
  unclear: { ...all('confused'), tilt: 0.05, sign: 'ask' },
  thinking: { ...all('thinking'), tilt: -0.025, sign: 'dots' },
  speaking: all('speaking'),
  acting: READY,
  asking: { ...all('hearing'), mouth: 'ready', tilt: 0.025 },
  done: WARM,
  problem: all('problem'),
  stopped: { ...ASLEEP, mouth: 'thinking' },
  // While she speaks
  playful: { ...all('playful'), tilt: -0.05, sign: 'ticks' },
  laugh: { ...all('laugh'), brows: '', sign: 'ticks' },
  love: { ...WARM, sign: 'heart' },
  wow: { ...all('confused'), mouth: 'laugh', sign: 'spark' },
}

// The design is measured in a picture of its own, in which her head is 708 wide and its middle is at 0.
const [ACROSS, DOWN, HEAD] = [1000, 700, 708]
// Her helmet, in the pixels of shell.webp, and how large it is in that picture.
const SHELL = { width: 1180, height: 880, x: 590, y: 448, scale: 0.72 }
/** How wide her head is: 70 % of the design, which was too large on a real screen (the user's wish). She grows when she has
 *  something to do with you. */
const HEADS: Record<Mode, number> = {
  off: 165, starting: 154, ready: 165, open: 196, hearing: 210, unclear: 210, thinking: 203, speaking: 231, acting: 147,
  asking: 189, done: 217, problem: 210, stopped: 182,
}
const LARGEST = Math.max(...Object.values(HEADS))
const AWAY = 110 // while she points at something
const extent = (head: number) => [head, Math.round(head * 0.8)] as const
/** The room she needs at home, her size there in each state, at work, and the part of her that takes clicks. */
export const SIZE = {
  home: extent(LARGEST), away: extent(AWAY), in: (mode: Mode) => extent(HEADS[mode]),
  hit: (mode: Mode) => extent(Math.round(HEADS[mode] * 0.6)),
}
/** How fast each part closes, changes and opens again. */
const SWAP: Record<Part, number> = { brows: 9, eyes: 11, mouth: 9, sign: 9 }
const SHUT = new Set(['warm', 'laugh', 'rest']) // eyes that are closed anyway
const EYES_Y = 548
const [CLOSES, OPENS, LEAVES] = [2.4, 1.4, 0.7] // into a ball and out of it, per second, and how far closed she flies off
const ROWS = { every: 11.4, high: 3.7 } // wide enough to stay even at her size
const DRIFTS = 3.2 // times longer than a flight
const NEAR = 40 // so far she only moves over, without becoming a ball
const STAYS = { clicked: 0.6, looked: 0.3 } // seconds at a place before she flies on
/** What does not wait until she has finished a flight: you want something from her. */
const URGENT = new Set<Mode>(['hearing', 'asking', 'problem', 'stopped'])
const SLIP = { every: 6.4, lasts: 0.16 } // of the picture, as a projection does

interface Picture { canvas: HTMLCanvasElement; scale: number }
type Pictures = Record<'shell' | 'atlas' | 'fx', Picture> & { ears: HTMLCanvasElement; core: HTMLCanvasElement; cushion: HTMLCanvasElement }

function paper(width: number, height: number): [HTMLCanvasElement, CanvasRenderingContext2D] | null {
  const canvas = document.createElement('canvas')
  canvas.width = Math.ceil(width)
  canvas.height = Math.ceil(height)
  const g = canvas.getContext('2d')
  if (!g) return null
  g.imageSmoothingQuality = 'high'
  return [canvas, g]
}

/** Her helmet without its ears, and the ears alone: when she closes into a ball they go in behind it. */
function split(shell: HTMLCanvasElement): [HTMLCanvasElement, HTMLCanvasElement] | null {
  const z = shell.width / SHELL.width
  const edge = [[279, 373.3], [287, 373.3], [328, 388.1], [399, 399.3], [481, 400.5], [563, 386.4], [624, 366.1], [677, 345.6]] as const
  const around = (g: CanvasRenderingContext2D) => {
    g.beginPath()
    for (const side of [-1, 1]) {
      g.moveTo((590 + side * 700) * z, 279 * z)
      for (const [y, x] of edge) g.lineTo((590 + side * x) * z, y * z)
      g.lineTo((590 + side * 700) * z, 685 * z)
      g.closePath()
    }
  }
  const [core, ears] = [paper(shell.width, shell.height), paper(shell.width, shell.height)]
  if (!core || !ears) return null
  core[1].drawImage(shell, 0, 0)
  core[1].globalCompositeOperation = 'destination-out'
  around(core[1])
  core[1].fill()
  around(ears[1])
  ears[1].clip()
  ears[1].drawImage(shell, 0, 0)
  return [core[0], ears[0]]
}

/** A soft dark cushion in her own shape: it quiets what is behind her and has no edge of its own. */
function cushion(shell: HTMLCanvasElement): HTMLCanvasElement | null {
  const [shape, soft] = [paper(ACROSS / 4, DOWN / 4), paper(ACROSS / 4, DOWN / 4)]
  if (!shape || !soft) return null
  const { width, height, x, y, scale } = SHELL
  const [canvas, g] = shape
  const z = scale / 4
  for (let i = 0; i < 6; i++) g.drawImage(shell, canvas.width / 2 - x * z, canvas.height / 2 - y * z, width * z, height * z)
  g.globalCompositeOperation = 'source-in'
  g.fillStyle = 'rgb(7,5,10)'
  g.fillRect(0, 0, canvas.width, canvas.height)
  const [, h] = soft
  for (const [blur, grown, alpha] of [[10, 1.07, 0.78], [8, 1.05, 0.62], [4, 1.02, 0.55]] as const) {
    const [wide, high] = [canvas.width * grown, canvas.height * grown]
    h.filter = `blur(${blur}px)`
    h.globalAlpha = alpha
    h.drawImage(canvas, (canvas.width - wide) / 2, (canvas.height - high) / 2, wide, high)
  }
  return soft[0]
}

/** Draws Luna as a hologram: a helmet, and on its glass a face made of light. She travels and works as a ball of light.
 *  After the user's design "Luna in use" (D115). */
export class Face extends Figure {
  protected readonly room = ROOM
  private readonly sources: Record<'shell' | 'atlas' | 'fx', HTMLImageElement>
  private pictures: Pictures | null = null
  private made = 0 // for which width in real pixels
  private shown: Record<Part, string> = { brows: '', eyes: 'rest', mouth: 'rest', sign: '' }
  private open: Record<Part, number> = { brows: 1, eyes: 1, mouth: 1, sign: 0 }
  private now = { tilt: 0, blush: 0, voice: 0 }
  private talk = 'speaking'
  private hold = 0
  private tap = 0
  private tapped: Spot = { x: 0, y: 0 }
  private fold = 0 // 0 her head, 1 the ball
  private folds = false
  private bound: Spot | null = null // where she is going, or is
  private leg: Leg | null = null
  private drifting = false
  private glance: Spot = { x: 0, y: 0 }
  private stays = 0
  private click: Spot | null = null // that she has still to show
  private out: { to: Spot; gone: () => void } | null = null
  private enters = false
  private readonly orb = new Orb()
  private readonly light = new Light()
  private readonly glass = document.createElement('canvas') // her head alone
  private readonly spare = document.createElement('canvas')

  constructor(canvas: HTMLCanvasElement, level: () => number, onMove?: (x: number, y: number) => void) {
    super(SIZE.in('starting'), BLUE, '96,178,255', canvas, level, onMove)
    const load = (url: string) => {
      const image = new Image()
      image.onload = this.wake
      image.src = url
      return image
    }
    this.sources = { shell: load(shellUrl), atlas: load(atlasUrl), fx: load(fxUrl) }
  }

  protected extent() {
    const { travelling, points, mode } = this.pose
    if (this.waits()) return [this.body.w, this.body.h] as const
    return travelling && points ? SIZE.away : SIZE.in(travelling ? 'acting' : mode)
  }

  protected busy(): boolean {
    return super.busy() || this.light.busy || this.fold !== (this.folds ? 1 : 0) || this.leg !== null || this.out !== null || this.stays > 0
  }

  private works(): boolean {
    return this.pose.mode === 'acting' || (this.pose.travelling && !this.pose.points)
  }

  show(pose: Pose): void {
    const before = this.pose
    super.show(pose)
    if (pose.mode === 'hearing') this.orb.done = false
    if (pose.mode === before.mode) return
    if (pose.mode === 'done') this.light.flare(1)
    else if (pose.mode === 'open' || pose.mode === 'hearing') this.light.flare(0.45)
  }

  /** Closed far enough to fly off. */
  private waits(): boolean {
    return this.folds && !this.leg && this.fold < LEAVES
  }

  /** For a flight she gathers into the ball, follows her path to its end, shows what she does there, and opens again. */
  protected before(dt: number, still: boolean): void {
    const { body, pose } = this
    const works = this.works()
    if (still || pose.held) {
      this.bound = this.leg = null
      this.folds = works
      this.fold = still ? Number(works) : between(0, this.fold + (works ? CLOSES : -OPENS) * dt, 1)
      if (still) this.go()
      return
    }
    const away = (to: Spot, from: Spot = body) => Math.hypot(to.x - from.x, to.y - from.y)
    if (pose.drifts && !this.out && !URGENT.has(pose.mode) && !works) {
      if (!this.bound || away(pose, this.bound) > 1) {
        this.bound = { x: pose.x, y: pose.y }
        this.leg = new Leg({ ...body }, this.bound, { x: body.vx, y: body.vy }, false, DRIFTS)
        this.drifting = true
      }
      this.folds = false
      this.fold = between(0, this.fold - OPENS * dt, 1)
      return
    }
    // Something came up in the middle of a drift.
    if (this.drifting) {
      this.drifting = false
      this.leg = this.bound = null
    }
    this.stays -= dt
    const free = !this.leg && !this.waits() && this.stays <= 0
    if (free || !this.bound || URGENT.has(pose.mode)) {
      const goal = this.out?.to ?? pose
      if (!this.bound || away(goal, this.bound) > 1) {
        this.bound = { x: goal.x, y: goal.y }
        // Led somewhere else in the middle of a flight, she turns with the speed she has.
        if (this.leg) this.leg = new Leg({ ...body }, this.bound, { x: body.vx, y: body.vy })
      }
    }
    const far = away(this.bound)
    if (!this.leg && far > NEAR) {
      if (!this.folds) this.orb.done = false
      this.folds = true
      if (this.fold >= LEAVES) {
        const speed = this.enters ? 2 / lasts(far) : 0
        this.leg = new Leg({ ...body }, this.bound, { x: (this.bound.x - body.x) * speed, y: (this.bound.y - body.y) * speed }, this.out !== null)
        this.enters = false
        this.orb.done = false
      }
    } else if (!this.leg && !works && this.stays <= 0 && away(pose) < NEAR) this.folds = false
    else if (works) this.folds = true
    this.fold = between(0, this.fold + (this.folds ? CLOSES : -OPENS) * dt, 1)
    if (!this.leg && far <= NEAR) this.showClick()
  }

  protected led(dt: number): Spot | null {
    const { leg } = this
    if (!leg) return null
    const at = leg.move(dt)
    if (leg.over) {
      this.leg = null
      this.stays = this.out ? 0 : STAYS.looked
      this.go()
    }
    return at
  }

  protected aim(): Spot {
    return this.waits() ? this.body : (this.bound ?? this.pose)
  }

  leave(to: Spot, gone: () => void): () => void {
    const out = { to, gone }
    this.out = out
    this.wake()
    return () => {
      if (this.out !== out) return
      this.out = null
      this.bound = null // turns round at once
    }
  }

  private go(): void {
    const { out } = this
    this.out = null
    out?.gone()
  }

  enter(from: Spot): void {
    this.jump(from.x, from.y)
    this.fold = 1
    this.folds = this.enters = true
  }

  /** Sparks are not drawn on her, where they would look like dirt. */
  protected near(spot: Spot): number {
    const { x, y, w, h } = this.body
    const [wide, high] = [mix(w / 2, BALL, this.fold), mix(h / 2, BALL, this.fold)]
    return Math.hypot((spot.x - x) / wide, (spot.y - y) / high) < 1 ? 0 : super.near(spot)
  }

  jump(x: number, y: number): void {
    super.jump(x, y)
    this.bound = { x, y }
    this.leg = this.out = null
    this.stays = 0
    this.light.forget()
  }

  protected clicked(): void {
    this.click = this.pose.target ?? { x: this.pose.x, y: this.pose.y }
  }

  /** She sits beside what she works on, so she leans over and taps it. The click itself did not wait for her. */
  private showClick(): void {
    const { click } = this
    if (!click) return
    this.click = null
    if (Math.hypot(click.x - this.body.x, click.y - this.body.y) > this.room.height / 2) return // she never went there
    this.tapped = click
    this.tap = 1
    this.stays = STAYS.clicked
    this.orb.done = true
    this.light.flash(click)
    this.burst(click, 30, '230,196,143', 220)
  }

  protected tone(): Colour {
    return BLUE
  }

  private look(): Look {
    const { mode, mood, dozes } = this.pose
    if (dozes) return ASLEEP
    return LOOKS[mood && (mode === 'speaking' || mode === 'done' || mode === 'ready' || mode === 'off') ? mood : mode]
  }

  /** Resized once, so that each picture afterwards is light. */
  private prepare(): Pictures | null {
    const across = Math.round(LARGEST * (this.canvas.width / parseFloat(this.canvas.style.width)))
    if (this.pictures && this.made === across) return this.pictures
    if (Object.values(this.sources).some((image) => !image.complete || !image.naturalWidth)) return null
    const scale = (across / HEAD) * SHELL.scale
    const make = (image: HTMLImageElement, to: number): Picture | null => {
      const made = paper(image.naturalWidth * to, image.naturalHeight * to)
      made?.[1].drawImage(image, 0, 0, made[0].width, made[0].height)
      return made && { canvas: made[0], scale: to }
    }
    const [shell, atlas, fx] = [
      make(this.sources.shell, scale), make(this.sources.atlas, Math.min(1, scale * 1.15)), make(this.sources.fx, Math.min(1, scale * 1.6)),
    ]
    this.made = across
    const parts = shell && split(shell.canvas)
    const dark = shell && cushion(shell.canvas)
    this.pictures = shell && atlas && fx && parts && dark ? { shell, atlas, fx, core: parts[0], ears: parts[1], cushion: dark } : null
    return this.pictures
  }

  /** What each part shows now: her usual look for this, and what moves in it. */
  private wanted(dt: number, still: boolean): Look {
    const { age, loud, pose } = this
    const want = { ...this.look() }
    if (still) return want
    if (pose.mode === 'speaking') {
      this.hold -= dt
      if (this.hold <= 0) {
        this.hold = 0.13
        this.talk = loud < 0.18 ? (pose.mood === 'laugh' ? 'laugh' : 'ready') : loud < 0.36 ? 'hearing' : loud < 0.8 ? 'speaking' : 'laugh'
      }
      want.mouth = this.talk
      if (pose.mood === 'playful' && age % 4.6 > 3.4) want.eyes = 'ready' // the end of a wink
    } else if (pose.mode === 'ready' && age % 11 > 9.4) Object.assign(want, { eyes: 'warm', brows: '', mouth: 'warm' })
    return want
  }

  protected paint(g: CanvasRenderingContext2D, frame: Frame): void {
    const pictures = this.prepare()
    if (!pictures) return
    const { body, time, now, shown, open, orb, fold, light } = this
    const { mode } = this.pose
    const { dt, still, share, pace, width } = frame
    const want = this.wanted(dt, still)
    for (const key of ['tilt', 'blush'] as const) now[key] = mix(now[key], want[key], share)
    const { gaze } = this.pose
    const towards = (to: number, most: number) => between(-1, to / 300, 1) * most
    this.glance.x = mix(this.glance.x, gaze && !still ? towards(gaze.x - body.x, 62) : 0, share)
    this.glance.y = mix(this.glance.y, gaze && !still ? towards(gaze.y - body.y, 42) : 0, share)
    now.voice = mix(now.voice, mode === 'speaking' ? this.loud * 13 : 0, still ? 1 : Math.min(1, dt * 20))
    for (const part of ['brows', 'eyes', 'mouth', 'sign'] as const) {
      const step = dt * (part === 'mouth' && mode === 'speaking' ? 26 : SWAP[part])
      if (shown[part] === want[part]) open[part] = still ? 1 : Math.min(1, open[part] + step)
      else {
        open[part] -= step
        if (open[part] <= 0.06 || still) {
          shown[part] = want[part]
          open[part] = still ? 1 : 0.06
        }
      }
    }

    // One body all the way through, from her helmet to the ball and back
    const half = Math.sin(Math.PI * fold)
    const full = width * 0.4065
    const breath = 1 + (this.folds ? 0.035 * Math.sin(Math.PI * Math.min(1, fold / 0.22)) : 0.05 * Math.sin(Math.PI * Math.min(1, fold / 0.3)))
    const radius = mix(full, BALL, ease(0.12, 0.98, fold)) * breath
    const ball: Ball = { fold, width, radius, size: radius / full, time, pace, still }
    const { x, y } = body
    const lit: Lit = {
      mode, time, dt, still, pace, x, y, width: width * mix(1, 0.36, fold), head: width, orb: fold, voice: this.loud,
      lift: !still && this.look() === LOOKS.laugh ? Math.sin(time * 13) * width * 0.004 : 0,
    }
    light.move(lit)
    orb.move(dt, ball)
    if (pace > 90 && fold > 0.6 && !still && Math.random() < 0.7) {
      const about = (size: number) => (Math.random() - 0.5) * size
      this.drops.push({
        x: x + about(30), y: y + about(24), vx: -body.vx * 0.1 + about(40), vy: -body.vy * 0.1 + about(40), age: 0, life: 0.9,
        size: 0.5 + Math.random() * 1.1, colour: '232,250,255',
      })
    }
    light.behind(g, lit)
    if (!still) orb.ribbon(g, ball, (ago) => light.past(ago, time))

    this.tap *= Math.exp(-dt * 7)
    g.save()
    g.translate(x + Math.sign(Math.round(this.tapped.x - x)) * this.tap * 30, y + lit.lift)
    if (fold > 0.02) orb.aura(g, ball)
    if (pace > 40 && fold > 0.6 && !still) {
      const way = Math.atan2(body.vy, body.vx)
      const stretch = 1 + Math.min(pace / 1100, 0.8) * fold
      g.rotate(way)
      g.scale(stretch, 1 / Math.sqrt(stretch))
      g.rotate(-way)
    }
    const pressed = 1 - this.tap * 0.28
    const wobble = still ? 0 : half * 0.045 * Math.sin(fold * 15 + time * 3)
    g.scale(pressed * (1 + wobble), pressed * (1 - wobble))
    g.imageSmoothingQuality = 'high'
    const unit = (width / HEAD) * ball.size
    const put = (image: HTMLCanvasElement, alpha: number, aside = 0) => {
      if (alpha < 0.01) return
      g.globalAlpha = alpha
      g.drawImage(image, (-ACROSS / 2) * unit + aside, (-DOWN / 2) * unit, ACROSS * unit, DOWN * unit)
      g.globalAlpha = 1
    }
    put(pictures.cushion, 0.96 * (1 - ease(0.1, 0.6, fold)))
    orb.glass(g, ball)
    const skin = 1 - ease(0.42, 0.86, fold)
    const head = skin > 0.01 && this.head(pictures, still)
    if (head) {
      this.fringe(head, width, 1 - ease(0, 0.3, fold), put)
      g.save()
      if (fold > 0.16) {
        g.beginPath()
        g.arc(0, 0, radius * mix(1.4, 1, ease(0.16, 0.5, fold)), 0, 2 * Math.PI)
        g.clip()
      }
      put(head, skin)
      g.restore()
    }
    if (fold > 0.02) orb.lines(g, ball)
    g.restore()
    light.scatter(g, lit, true)
  }

  /** Her outline once in blue and once in rose, a little to each side, as in a projection. */
  private fringe(head: HTMLCanvasElement, width: number, much: number, put: (image: HTMLCanvasElement, alpha: number, aside: number) => void): void {
    const { spare } = this
    const g = spare.getContext('2d')
    if (!g || much < 0.02) return
    if (spare.width !== head.width || spare.height !== head.height) [spare.width, spare.height] = [head.width, head.height]
    const aside = width * (0.0096 + 0.0048 * Math.sin(this.time * 1.7)) * much
    for (const [colour, to] of [[ROSE, -aside], [BLUE, aside]] as const) {
      g.globalCompositeOperation = 'copy'
      g.drawImage(head, 0, 0)
      g.globalCompositeOperation = 'source-in'
      g.fillStyle = `rgb(${rgb(colour)})`
      g.fillRect(0, 0, spare.width, spare.height)
      put(spare, 0.3 * much, to)
    }
  }

  /** Her head on a paper of its own, so that light can fall on it without falling on what is behind her. */
  private head(pictures: Pictures, still: boolean): HTMLCanvasElement | null {
    const { glass, now, time, fold } = this
    const { mode } = this.pose
    const asleep = mode === 'stopped' || mode === 'starting'
    const scale = this.made / HEAD
    const [across, down] = [Math.ceil(ACROSS * scale), Math.ceil(DOWN * scale)]
    if (glass.width !== across || glass.height !== down) [glass.width, glass.height] = [across, down]
    const g = glass.getContext('2d')
    if (!g) return null
    g.setTransform(1, 0, 0, 1, 0, 0)
    g.globalAlpha = 1
    g.globalCompositeOperation = 'source-over'
    g.clearRect(0, 0, across, down)
    g.imageSmoothingQuality = 'high'
    g.setTransform(scale, 0, 0, scale, across / 2, down / 2)
    g.save()
    g.rotate(now.tilt)
    g.scale(SHELL.scale, SHELL.scale)
    this.helmet(g, pictures)
    // Everything on the glass is light, so it is added to it.
    g.save()
    g.scale(0.97, 1)
    g.translate(0, -SHELL.y)
    g.globalCompositeOperation = 'lighter'
    g.save()
    g.translate(this.glance.x, this.glance.y)
    this.features(g, pictures.atlas, still, asleep, 1 - ease(0.02, 0.26, fold))
    g.restore()
    // The lights on her ears breathe, and follow the voice: hers, and yours while she listens.
    const voice = mode === 'hearing' ? this.loud * 13 : now.voice
    const light = asleep ? 0 : (still ? 0.5 : 0.5 + 0.5 * Math.sin(time * 2)) * 0.2 + voice * 0.022
    g.globalCompositeOperation = 'source-atop'
    for (const x of [-472, 472]) {
      const soft = g.createRadialGradient(x, 480, 0, x, 480, 110)
      soft.addColorStop(0, `rgba(${rgb(ROSE)},${light})`)
      soft.addColorStop(1, `rgba(${rgb(ROSE)},0)`)
      g.fillStyle = soft
      g.fillRect(x - 110, 370, 220, 220)
    }
    g.restore()
    if (fold < 0.05) this.sign(g, pictures.fx, still)
    g.restore()
    this.projection(g, still)
    if (!still) this.slip(g, scale)
    return glass
  }

  private helmet(g: CanvasRenderingContext2D, { shell, ears, core }: Pictures): void {
    const { width, height, x, y } = SHELL
    const { fold } = this
    if (fold < 0.01) {
      g.drawImage(shell.canvas, -x, -y, width, height)
      return
    }
    const inwards = ease(0, 0.42, fold)
    for (const side of [-1, 1]) {
      g.save()
      g.beginPath()
      g.rect(side < 0 ? -900 : 0, -700, 900, 1400)
      g.clip()
      g.globalAlpha = 1 - ease(0.3, 0.46, fold)
      g.translate(-side * inwards * 105, 14)
      g.scale(1 - inwards * 0.35, 1 - inwards * 0.5)
      g.drawImage(ears, -x, -y - 14, width, height)
      g.restore()
    }
    g.save()
    g.globalCompositeOperation = 'destination-out'
    for (let i = 0; i < 5; i++) g.drawImage(core, -x, -y, width, height)
    g.restore()
    g.drawImage(core, -x, -y, width, height)
  }

  /** Measured from the middle of her face to the side, and from the top of her helmet. */
  private features(g: CanvasRenderingContext2D, atlas: Picture, still: boolean, asleep: boolean, seen: number): void {
    const { time, now, shown, open } = this
    const speaking = this.pose.mode === 'speaking'
    // Squeezed towards one line, as eyelids do.
    const piece = (name: string, alpha: number, squeeze: number, line: number, half = false) => {
      const found = PIECES[name]
      if (!found || alpha * seen <= 0.01) return
      const [left, top, whole, height, x, y] = found
      const width = half ? Math.min(whole, -x) : whole
      const z = atlas.scale
      g.save()
      g.globalAlpha = alpha * seen
      g.translate(0, line)
      g.scale(1, squeeze)
      g.drawImage(atlas.canvas, left * z, top * z, width * z, height * z, x, y - line, width, height)
      g.restore()
    }
    const pair = (set: string, left: string, right: string, alpha: number, squeeze: number, line: number, down = 0) => {
      const own = PIECES[set + right] !== undefined
      for (const side of [1, -1]) {
        g.save()
        g.translate(0, down)
        g.scale(side > 0 ? 0.95 : own ? 1.06 : -0.95, 1)
        // The eye that winks stays as it is.
        const winks = side < 0 && own && set === 'playful'
        piece(set + (side < 0 && own ? right : left), alpha, winks ? 1 : squeeze, line)
        g.restore()
      }
    }
    const lift = speaking && !still ? -Math.max(0, Math.sin(time * 1.7)) * 7 : 0
    if (shown.brows) pair(shown.brows, 'a', 'b', open.brows, 1, 370, lift + (1 - open.brows) * 8)
    const beat = time % 4.9
    const blink = still || asleep || beat > 0.26 ? 0 : 1 - Math.abs(beat - 0.13) / 0.13
    const shut = SHUT.has(shown.eyes)
    const wide = Math.max(0.1, shut ? 1 : 1 - blink) * Math.max(0.12, open.eyes)
    if (!shut && wide < 0.24 && blink > 0.5 && shown.eyes !== 'playful') pair('rest', 'l', 'q', 1, 1, EYES_Y, -6)
    else pair(shown.eyes, 'l', 'q', 1, wide, EYES_Y)
    g.save()
    if (shown.mouth !== 'thinking') g.translate(-11.4, 0)
    g.scale(0.95 * mix(0.8, 1, open.mouth), 1)
    const wider = speaking && (shown.mouth === 'speaking' || shown.mouth === 'laugh') ? 0.7 + now.voice * 0.034 : 1
    piece(shown.mouth + 'm', 1, Math.max(0.15, open.mouth) * wider, 672)
    g.restore()
    for (const side of [1, -1]) {
      g.save()
      g.scale(side * 0.95, 1)
      piece((shown.eyes === 'warm' ? 'warm' : 'ready') + 's', now.blush, 1, 650, true)
      g.restore()
    }
  }

  /** Beside her head: she thinks, does not understand, or has a heart for it. */
  private sign(g: CanvasRenderingContext2D, fx: Picture, still: boolean): void {
    const [name, open] = [this.shown.sign as Look['sign'], this.open.sign]
    if (!name || open <= 0.07) return
    const { time } = this
    const [left, top, width, height] = SIGNS[name]
    const z = fx.scale
    const beat = still ? 0 : Math.sin(time * (name === 'heart' ? 5 : 3)) * 0.05
    const size = 1.1 * (0.6 + 0.4 * open) * (1 + beat)
    g.save()
    g.translate(450, 120 - SHELL.y)
    g.scale(size, size)
    const count = name === 'dots' ? 3 : 1
    const wide = width / count
    for (let i = 0; i < count; i++) {
      const wave = count === 1 || still ? 1 : Math.max(0, Math.sin(time * 4 - i * 0.9))
      g.globalAlpha = open * (count === 1 ? 1 : 0.5 + 0.5 * wave)
      g.drawImage(
        fx.canvas, (left + i * wide) * z, top * z, wide * z, height * z,
        -width / 2 + i * wide, -height / 2 - (count === 1 || still ? 0 : wave * 8), wide, height,
      )
    }
    g.restore()
  }

  /** Colour that drifts through her, a passing band of light, and fine rows one can see through. */
  private projection(g: CanvasRenderingContext2D, still: boolean): void {
    const time = still ? 0 : this.time
    const [left, top] = [-ACROSS / 2, -DOWN / 2]
    g.save()
    g.globalCompositeOperation = 'source-atop'
    const middle = Math.cos(time * 0.6) * 420
    const drift = g.createLinearGradient(middle - 420, -230, middle + 420, 250)
    const [blue, rose] = [rgb(BLUE), rgb(ROSE)]
    for (const [at, colour, alpha] of [[0, blue, 0], [0.3, rose, 0.2], [0.5, '255,255,255', 0.13], [0.7, blue, 0.22], [1, rose, 0]] as const) {
      drift.addColorStop(at, `rgba(${colour},${alpha})`)
    }
    g.fillStyle = drift
    g.fillRect(left, top, ACROSS, DOWN)
    const at = still ? -50 : DOWN / 2 + 110 - ((time * 0.17) % 1.7) * (DOWN + 220)
    const band = g.createLinearGradient(0, at - 70, 0, at + 70)
    band.addColorStop(0, 'rgba(255,255,255,0)')
    band.addColorStop(0.5, 'rgba(255,255,255,.3)')
    band.addColorStop(1, 'rgba(255,255,255,0)')
    g.fillStyle = band
    g.fillRect(left, at - 70, ACROSS, 140)
    g.globalCompositeOperation = 'destination-out'
    g.fillStyle = 'rgba(0,0,0,.24)'
    for (let y = top + ((time * 14) % ROWS.every); y < -top; y += ROWS.every) g.fillRect(left, y, ACROSS, ROWS.high)
    const flicker = still ? 0 : 0.04 + 0.035 * Math.sin(time * 23) * Math.sin(time * 7.7)
    g.fillStyle = `rgba(0,0,0,${flicker})`
    g.fillRect(left, top, ACROSS, DOWN)
    g.restore()
  }

  /** Now and then the picture slips for an instant. */
  private slip(g: CanvasRenderingContext2D, scale: number): void {
    const { time, glass, spare } = this
    if ((time + 1.3) % SLIP.every > SLIP.lasts) return
    const copy = spare.getContext('2d')
    if (!copy) return
    if (spare.width !== glass.width || spare.height !== glass.height) [spare.width, spare.height] = [glass.width, glass.height]
    copy.globalCompositeOperation = 'copy'
    copy.drawImage(glass, 0, 0)
    g.save()
    g.setTransform(1, 0, 0, 1, 0, 0)
    const high = Math.round(DOWN * scale * 0.055)
    for (let i = 0; i < 3; i++) {
      const y = Math.round((0.2 + 0.22 * i + 0.1 * Math.sin(time * 40 + i)) * glass.height)
      g.clearRect(0, y, glass.width, high)
      g.drawImage(spare, 0, y, glass.width, high, Math.sin(time * 90 + i * 2) * glass.width * 0.022, y, glass.width, high)
    }
    g.restore()
  }
}
