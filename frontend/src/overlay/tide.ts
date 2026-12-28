import type { Mode } from './director'
import { between, Figure, mix, TURN, type Colour, type Frame, type Spot } from './figure'

const AQUA: Colour = [159, 227, 218]
const FOAM: Colour = [201, 245, 239]
const AMBER: Colour = [240, 207, 152]
const CLICK = '230,196,143'

/** Height, waves, speed, roughness, how much of a ring, how much of a tick, colour. */
const LOOKS: Record<Mode, [number, number, number, number, number, number, Colour]> = {
  off: [0, 1, 0, 0, 0, 0, [125, 138, 150]],
  starting: [4, 4, 7, 0, 0, 0, AQUA],
  ready: [2.4, 1.5, 1.2, 0, 0, 0, AQUA],
  open: [5.5, 2.1, 2.4, 0, 0, 0, FOAM],
  hearing: [16, 4.6, 11, 0.55, 0, 0, FOAM],
  unclear: [8.5, 1.7, 2, 0, 0, 0, AMBER],
  thinking: [3, 2, 4, 0, 1, 0, [180, 232, 255]],
  speaking: [14, 2.9, 6.5, 0, 0, 0, AQUA],
  acting: [2, 1, 4, 0, 1, 0, AQUA],
  asking: [8.5, 2.4, 2.6, 0, 0, 0, AMBER],
  done: [0, 1, 1, 0, 0, 1, [166, 239, 192]],
  problem: [6.5, 3.2, 1.4, 0.8, 0, 0, [255, 157, 143]],
  stopped: [0, 1, 0, 0, 0, 0, [255, 255, 255]],
}
const RIM = new Set<Mode>(['thinking', 'asking', 'starting', 'open'])
export const SIZE = { home: [264, 52], away: [34, 34] } as const
const STRANDS = 4
const POINTS = 80

interface Wave extends Spot { width: number; height: number; age: number; life: number; grow: number; colour: string }

/** Draws Luna: a dark capsule with a tide of four strands, which bends into a ring or a tick. */
export class Tide extends Figure {
  private tide = { amp: 0, freq: 1.2, speed: 1, jag: 0, ring: 0, check: 0 }
  private phase = 0
  private quiet = 0 // since the last ripple
  private waves: Wave[] = []
  private trail: (Spot & { age: number })[] = []

  constructor(canvas: HTMLCanvasElement, level: () => number, onMove?: (x: number, y: number) => void) {
    super(SIZE.home, AQUA, '166,239,192', canvas, level, onMove)
  }

  protected extent() {
    return this.pose.travelling ? SIZE.away : SIZE.home
  }

  protected busy(): boolean {
    return super.busy() || this.waves.length > 0
  }

  jump(x: number, y: number): void {
    super.jump(x, y)
    this.trail = []
  }

  protected clicked(): void {
    const { x, y } = this.pose
    this.burst({ x, y }, 34, CLICK, 260)
    for (const wait of [0, 0.1, 0.22]) {
      this.waves.push({ x, y, width: 24, height: 24, age: -wait, life: 0.8, grow: 90, colour: CLICK })
    }
  }

  protected tone(): Colour {
    return LOOKS[this.pose.mode][6]
  }

  protected paint(g: CanvasRenderingContext2D, frame: Frame): void {
    const { body, tide } = this
    const { mode } = this.pose
    const { still, share, colour: col, pace, width, height, talking } = frame
    const small = between(0, (150 - width) / 100, 1)
    const [amp, freq, speed, jag, ring, check] = LOOKS[mode]
    const wanted = { amp, freq, speed, jag, ring, check }
    for (const key of Object.keys(wanted) as (keyof typeof wanted)[]) tide[key] += (wanted[key] - tide[key]) * share
    this.phase += frame.dt * tide.speed
    const phase = still ? 1.3 : this.phase
    if (!still) this.sprinkle(frame.dt, pace, col, width, height)
    this.drawTrail(g, frame.dt, col, small)
    this.drawWaves(g, frame.dt)

    const { age } = this
    const shake = mode === 'problem' && !still ? Math.sin(age * 42) * 10 * Math.exp(-age * 6) : 0
    const hop = mode === 'done' && !still ? -Math.abs(Math.sin(age * 9)) * 14 * Math.exp(-age * 3.5) : 0
    const tilt = mode === 'unclear' ? -0.1 * (still ? 1 : 1 - Math.exp(-age * 7) * Math.cos(age * 14)) : 0
    g.translate(body.x + shake, body.y + hop)

    const breath = still ? 0.5 : 0.5 + 0.5 * Math.sin(this.time * 1.6)
    const eager = mode === 'thinking' || mode === 'asking' ? 0.14 : 0
    const glow = mode === 'off' ? 0 : 0.1 + breath * 0.05 + this.loud * 0.3 + eager
    g.save()
    g.scale(width / 80 + 0.5, 1)
    const aura = g.createRadialGradient(0, 0, 4, 0, 0, 66)
    aura.addColorStop(0, `rgba(${col},${glow})`)
    aura.addColorStop(1, `rgba(${col},0)`)
    g.fillStyle = aura
    g.beginPath()
    g.arc(0, 0, 66, 0, TURN)
    g.fill()
    g.restore()

    g.rotate(tilt)
    if (small > 0.3 && pace > 40) {
      // Like a drop, longer in the direction of her flight.
      const way = Math.atan2(body.vy, body.vx)
      const stretch = 1 + Math.min(pace / 900, 0.9)
      g.rotate(way)
      g.scale(stretch, 1 / Math.sqrt(stretch))
      g.rotate(-way)
    }
    const w = width + this.loud * 8
    const h = height + this.loud * 5
    const skin = g.createLinearGradient(0, -h / 2, 0, h / 2)
    skin.addColorStop(0, '#202b37')
    skin.addColorStop(1, '#090e14')
    g.globalAlpha = mode === 'off' ? 0.7 : 1
    g.shadowColor = 'rgba(0,0,0,.45)'
    g.shadowBlur = 26
    g.shadowOffsetY = 12
    g.fillStyle = skin
    g.beginPath()
    g.roundRect(-w / 2, -h / 2, w, h, h / 2)
    g.fill()
    g.shadowColor = 'transparent'
    g.strokeStyle = 'rgba(255,255,255,.16)'
    g.lineWidth = 1
    g.stroke()
    if (RIM.has(mode)) {
      const around = 2 * (w - h) + Math.PI * h
      g.setLineDash([around * 0.16, around * 0.84])
      g.lineDashOffset = -phase * (mode === 'asking' ? 38 : 26)
      g.strokeStyle = `rgba(${col},.95)`
      g.lineWidth = 1.8
      g.stroke()
      g.setLineDash([])
    }
    g.beginPath()
    g.roundRect(-w / 2 + 1, -h / 2 + 1, w - 2, h - 2, h / 2)
    g.clip()
    this.drawTide(g, w, h, phase, col, talking)
    this.drawSigns(g, w, breath)
  }

  /** Drops behind her in flight, ripples when she talks, drops towards her when you do. */
  private sprinkle(dt: number, pace: number, colour: string, width: number, height: number): void {
    const { body, pose, loud } = this
    const about = (size: number) => (Math.random() - 0.5) * size
    if (pace > 90) {
      this.trail.push({ x: body.x, y: body.y, age: 0 })
      if (Math.random() < 0.8) {
        this.drops.push({
          x: body.x + about(16), y: body.y + about(16), vx: -body.vx * 0.12 + about(50),
          vy: -body.vy * 0.12 + about(50), age: 0, life: 0.7, size: 1 + Math.random() * 1.8, colour,
        })
      }
    }
    this.quiet += dt
    if (pose.mode === 'speaking' && loud > 0.5 && this.quiet > 0.28) {
      this.quiet = 0
      this.waves.push({ x: body.x, y: body.y, width, height, age: 0, life: 1.1, grow: 34, colour })
    }
    if (pose.mode === 'hearing' && Math.random() < loud * 0.9) {
      const way = Math.random() * TURN
      const [x, y] = [body.x + Math.cos(way) * (width / 2 + 62), body.y + Math.sin(way) * (height / 2 + 44)]
      this.drops.push({
        x, y, vx: (body.x - x) * 1.5, vy: (body.y - y) * 1.5, age: 0, life: 0.55, size: 1.2 + loud * 1.4, colour,
      })
    }
  }

  private drawTrail(g: CanvasRenderingContext2D, dt: number, colour: string, small: number): void {
    this.trail.forEach((p) => (p.age += dt))
    this.trail = this.trail.filter((p) => p.age < 0.32 && this.near(p) > 0)
    const { trail, body } = this
    const [first] = trail
    if (!first || trail.length < 3) return
    const left: Spot[] = []
    const right: Spot[] = []
    trail.forEach((p, i) => {
      const from = trail[Math.max(0, i - 1)] ?? p
      const to = trail[Math.min(trail.length - 1, i + 1)] ?? p
      const across = Math.atan2(to.y - from.y, to.x - from.x) + Math.PI / 2
      const wide = 10 * (i / (trail.length - 1)) * small
      left.push({ x: p.x + Math.cos(across) * wide, y: p.y + Math.sin(across) * wide })
      right.unshift({ x: p.x - Math.cos(across) * wide, y: p.y - Math.sin(across) * wide })
    })
    const fade = g.createLinearGradient(first.x, first.y, body.x, body.y)
    fade.addColorStop(0, `rgba(${colour},0)`)
    fade.addColorStop(1, `rgba(${colour},.55)`)
    g.fillStyle = fade
    g.beginPath()
    for (const p of [...left, ...right]) g.lineTo(p.x, p.y)
    g.closePath()
    g.fill()
  }

  private drawWaves(g: CanvasRenderingContext2D, dt: number): void {
    this.waves.forEach((wave) => (wave.age += dt))
    this.waves = this.waves.filter((wave) => wave.age < wave.life)
    for (const wave of this.waves) {
      if (wave.age < 0) continue
      const part = wave.age / wave.life
      const grown = wave.grow * (1 - (1 - part) ** 3)
      g.strokeStyle = `rgba(${wave.colour},${0.55 * (1 - part)})`
      g.lineWidth = 1.5
      g.beginPath()
      g.roundRect(
        wave.x - wave.width / 2 - grown, wave.y - wave.height / 2 - grown * 0.6,
        wave.width + grown * 2, wave.height + grown * 1.2, 999,
      )
      g.stroke()
    }
  }

  private drawTide(
    g: CanvasRenderingContext2D, w: number, h: number, phase: number, colour: string, talking: boolean,
  ): void {
    const { tide, loud } = this
    const { mode } = this.pose
    const half = Math.max(10, w / 2 - (mode === 'ready' ? 30 : 16) - 4)
    const shift = mode === 'ready' ? 10 : 0 // makes room for the sign that the microphone is on
    const broken = mode === 'problem'
    g.globalCompositeOperation = 'lighter'
    for (let s = STRANDS - 1; s >= 0; s--) {
      const line: [number, number][] = []
      for (let i = 0; i <= POINTS; i++) {
        const u = i / POINTS
        const ends = Math.sin(Math.PI * u) ** 1.6
        const a = u * tide.freq * TURN - phase * (1 + s * 0.23) + s * 1.7
        const soft = Math.sin(a) + 0.35 * Math.sin(a * 2.3 + phase * 0.7)
        const sharp = Math.sin(u * 47 + phase * 2 + s) * Math.sin(u * 17 - phase * 1.3)
        const amp = tide.amp * (talking ? 0.35 + loud : 1) * (1 - s * 0.17)
        let x = mix(-half, half, u) + shift
        let y = ends * amp * mix(soft, sharp * 1.6, tide.jag)
        if (broken) y += (u < 0.5 ? u : u - 1) * 16
        const way = u * 6.1 + phase * (0.9 + s * 0.22) + s * 1.4
        const radius = Math.min(13, h / 2 - 6) + Math.sin(way * 3 + phase + s) * (0.6 + s * 0.7)
        x = mix(x, Math.cos(way) * radius, tide.ring)
        y = mix(y, Math.sin(way) * radius, tide.ring)
        const down = u < 0.38
        x = mix(x, down ? mix(-18, -6, u / 0.38) : mix(-6, 19, (u - 0.38) / 0.62), tide.check)
        y = mix(y, down ? mix(0, 10, u / 0.38) : mix(10, -11, (u - 0.38) / 0.62), tide.check)
        line.push([x, y])
      }
      const shade = s === 2 ? CLICK : colour
      const alpha = ([1, 0.65, 0.5, 0.3][s] ?? 0) * (mode === 'off' ? 0.6 : 1)
      for (const [thick, strong] of [[7, alpha * 0.14], [s === 0 ? 1.7 : 1, alpha]] as const) {
        g.beginPath()
        line.forEach(([x, y], i) => {
          if (broken && i > 36 && i < 46) return
          if (i === 0 || (broken && i === 46)) g.moveTo(x, y)
          else g.lineTo(x, y)
        })
        g.strokeStyle = `rgba(${shade},${strong})`
        g.lineWidth = thick
        g.stroke()
      }
    }
    if (mode === 'thinking') {
      for (let i = 0; i < 9; i++) {
        const way = phase * 1.5 - i * 0.2
        g.fillStyle = `rgba(255,255,255,${0.9 - i * 0.1})`
        g.beginPath()
        g.arc(Math.cos(way) * 14, Math.sin(way) * 14, 2.6 - i * 0.22, 0, TURN)
        g.fill()
      }
    }
    if (mode === 'stopped') {
      g.strokeStyle = '#fff'
      g.lineWidth = 2.4
      for (const x of [-half, half]) {
        g.beginPath()
        g.moveTo(x, -11)
        g.lineTo(x, 11)
        g.stroke()
      }
    }
    g.globalCompositeOperation = 'source-over'
  }

  /** The microphone is on, or it is off. */
  private drawSigns(g: CanvasRenderingContext2D, w: number, breath: number): void {
    const { mode } = this.pose
    if (mode === 'ready') {
      const x = -w / 2 + 24
      g.fillStyle = '#fff'
      g.beginPath()
      g.arc(x, 0, 3, 0, TURN)
      g.fill()
      g.strokeStyle = `rgba(255,255,255,${0.35 + breath * 0.3})`
      g.lineWidth = 1
      g.beginPath()
      g.arc(x, 0, 6.5, 0, TURN)
      g.stroke()
    } else if (mode === 'off') {
      g.strokeStyle = '#aab6c0'
      g.lineWidth = 1.8
      g.beginPath()
      g.moveTo(-9, -10)
      g.lineTo(9, 10)
      g.stroke()
    }
  }
}
