import type { Mode } from './director'
import { mix, TURN, type Colour, type Spot } from './figure'

/** Her light is blue on one side and rose on the other. */
export const BLUE: Colour = [96, 178, 255]
export const ROSE: Colour = [255, 168, 226]
/** What is drawn around her. */
export const ROOM = { width: 900, height: 680 }

interface Glow { strength: number; speed: number; reach: number; drift: number }
const glow = (strength: number, speed: number, reach: number, drift: number): Glow => ({ strength, speed, reach, drift })

/** How strong, how fast its colours travel, how far, whether the motes gather or spread. */
const LIGHT: Record<Mode, Glow> = {
  off: glow(0.1, 0.15, 0.8, 0),
  starting: glow(0.5, 1.6, 0.8, -0.4),
  ready: glow(0.78, 0.55, 1, 0.08),
  open: glow(0.8, 0.9, 1.05, -0.15),
  hearing: glow(0.85, 1.1, 1.08, -0.6),
  unclear: glow(0.6, -0.7, 1.05, 0.1),
  thinking: glow(0.95, 2.5, 0.92, -0.2),
  speaking: glow(0.8, 0.9, 1.04, 0.5),
  acting: glow(1, 1.8, 0.95, 0.15),
  asking: glow(0.85, 0.4, 1, 0),
  done: glow(1, 1.3, 1.12, 0.6),
  problem: glow(0.45, 0.25, 0.9, 0.05),
  stopped: glow(0.3, 0.05, 0.8, 0),
}
const COARSE = 1 // smaller and enlarged would be lighter, but shows the fine pattern of the browser's gradients as a grid
const PUFFS = 16
const SEEN = 0.75 // seconds that the comet looks back
const LONGEST = 300 // of the comet, so that it ends before the paper does

export interface Lit extends Spot {
  mode: Mode
  time: number
  dt: number
  still: boolean
  width: number // of her head, or of the ball she is in flight
  head: number
  orb: number // 0 a head, 1 a ball of light
  lift: number
  voice: number // 0 to 1
  pace: number
}

type Blob = (x: number, y: number, radius: number, tint: number[], alpha: number) => void
/** How far below her chin the beam begins. */
export const BEAM = 54

export const rgb = (colour: number[]) => colour.map((v) => Math.max(0, Math.min(255, Math.round(v)))).join(',')

/** The living light around her face: mist that follows her outline, a comet in flight, motes, and swells
 *  of her voice. After "Luna in use", the user's design. */
export class Light {
  private readonly now: Glow = { ...LIGHT.starting }
  private phase = 0
  private bloom = 0
  private fastest = 0
  private path: (Spot & { time: number })[] = []
  private flashes: (Spot & { age: number })[] = []
  private readonly mist = document.createElement('canvas')
  private readonly motes = Array.from({ length: 16 }, (_, i) => ({
    way: i * 2.4, out: (i * 0.618) % 1, speed: 0.5 + ((i * 0.37) % 0.8), size: 0.6 + ((i * 0.53) % 1), other: (i * 0.71) % 1,
  }))

  /** A short flare: something has begun, or has worked. */
  flare(much: number): void {
    this.bloom = Math.max(this.bloom, much)
  }

  flash({ x, y }: Spot): void {
    this.flashes.push({ x, y, age: 0 }, { x, y, age: -0.12 })
  }

  get busy(): boolean {
    return this.flashes.length > 0
  }

  forget(): void {
    this.path = []
  }

  move(lit: Lit): void {
    const { mode, dt, still, pace, x, y, time, voice } = lit
    const { now } = this
    const want = LIGHT[mode]
    const share = still ? 1 : 1 - Math.exp(-dt * 4)
    for (const key of ['strength', 'speed', 'reach', 'drift'] as const) now[key] = mix(now[key], want[key], share)
    if (this.fastest > 260 && pace < 120) {
      this.flare(0.7) // she has arrived
      this.fastest = 0
    }
    this.fastest = Math.max(this.fastest * 0.97, pace)
    this.bloom *= Math.exp(-dt * 2.4)
    if (!still) this.phase += dt * (now.speed + (Math.sign(now.speed) || 1) * (this.bloom * 2 + voice * 0.7))
    this.path.push({ x, y, time })
    while (this.path.length > 2 && time - (this.path[0]?.time ?? time) > SEEN) this.path.shift()
    this.flashes.forEach((flash) => (flash.age += dt))
    this.flashes = this.flashes.filter((flash) => flash.age < 0.8)
    if (still) return
    for (const mote of this.motes) {
      mote.out = (mote.out + dt * now.drift * mote.speed * 0.55 + 1) % 1
      mote.way += dt * mote.speed * (0.25 + Math.abs(now.speed) * 0.3)
    }
  }

  /** Where she was a moment ago: this is what makes the light trail and catch up. */
  past(ago: number, time: number): Spot {
    const { path } = this
    let i = path.length - 1
    while (i > 0 && time - (path[i]?.time ?? 0) < ago) i--
    const from = path[i] ?? { x: 0, y: 0, time }
    const to = path[Math.min(i + 1, path.length - 1)] ?? from
    const passed = to.time - from.time
    const share = passed > 0 ? Math.max(0, Math.min(1, (time - ago - from.time) / passed)) : 0
    return { x: mix(from.x, to.x, share), y: mix(from.y, to.y, share) }
  }

  private flicker({ mode, still, time }: Lit): number {
    return mode === 'problem' && !still ? 0.75 + 0.25 * Math.sin(time * 9) * Math.sin(time * 5.3) : 1
  }

  /** Everything behind her. */
  behind(g: CanvasRenderingContext2D, lit: Lit): void {
    const { now, mist, phase, bloom } = this
    const { mode, time, still, width: w, voice, x } = lit
    const [across, down] = [Math.ceil(ROOM.width / COARSE), Math.ceil(ROOM.height / COARSE)]
    if (mist.width !== across) [mist.width, mist.height] = [across, down]
    const m = mist.getContext('2d')
    if (!m) return
    const [left, top] = [Math.round(x - ROOM.width / 2), Math.round(lit.y - ROOM.height / 2)]
    m.setTransform(1 / COARSE, 0, 0, 1 / COARSE, -left / COARSE, -top / COARSE)
    m.clearRect(left, top, ROOM.width, ROOM.height)
    m.globalCompositeOperation = 'lighter'
    const y = lit.y + lit.lift
    const breath = still ? 0.5 : 0.5 + 0.5 * Math.sin(time * (mode === 'asking' ? 2.6 : 1.25))
    const power = 0.8 * now.strength * this.flicker(lit) * (0.78 + breath * 0.3 + voice * 0.4 + bloom * 0.7)
    const grown = now.reach * (1 + breath * 0.05 + voice * 0.14 + bloom * 0.35)
    const blob = (px: number, py: number, radius: number, tint: number[], alpha: number) => {
      const soft = m.createRadialGradient(px, py, 0, px, py, radius)
      const c = rgb(tint)
      soft.addColorStop(0, `rgba(${c},${alpha})`)
      soft.addColorStop(0.45, `rgba(${c},${alpha * 0.42})`)
      soft.addColorStop(1, `rgba(${c},0)`)
      m.fillStyle = soft
      m.fillRect(px - radius, py - radius, radius * 2, radius * 2)
    }
    const third = BLUE.map((v, i) => (v + (ROSE[i] ?? v)) / 2 + 20)
    blob(x, y, Math.min(ROOM.height / 2 - 6, w * 1.2 * grown), BLUE, 0.2 * power)
    // Hugs her outline. The colours travel round it, and it licks upwards a little.
    for (let i = 0; i < PUFFS; i++) {
      const way = (i / PUFFS) * TURN
      const wave = Math.sin(way * 2 + phase * 1.3) * 0.5 + Math.sin(way * 3 - phase * 0.9 + 1.7) * 0.5
      const hue = 0.5 + 0.5 * Math.sin(way - phase * 1.1)
      const up = Math.max(0, -Math.sin(way))
      const p = this.past(0.01 + (0.5 + 0.5 * wave) * 0.04, time)
      const out = (1 + 0.1 * wave + up * 0.07 * (1 + wave)) * grown
      blob(
        p.x + Math.cos(way) * w * 0.42 * out, p.y + lit.lift + Math.sin(way) * w * 0.32 * out, w * (0.34 + 0.07 * wave),
        hue > 0.66 ? ROSE : hue > 0.33 ? third : BLUE, (0.25 + 0.09 * wave) * power,
      )
    }
    this.comet(blob, lit, power)
    // Her voice leaves as soft swells of light, yours comes in.
    if (!still && (mode === 'speaking' || mode === 'hearing')) {
      for (const half of [0, 0.5]) {
        const part = (time * 0.55 + half) % 1
        const out = mode === 'hearing' ? 1 - part : part
        const radius = w * (0.45 + out * 0.75)
        m.save()
        m.translate(x, y)
        m.scale(1, 0.8)
        const ring = m.createRadialGradient(0, 0, radius * 0.45, 0, 0, radius)
        ring.addColorStop(0, `rgba(${rgb(BLUE)},0)`)
        ring.addColorStop(0.6, `rgba(${rgb(BLUE)},${Math.sin(Math.PI * out) * 0.2})`)
        ring.addColorStop(1, `rgba(${rgb(BLUE)},0)`)
        m.fillStyle = ring
        m.fillRect(-radius, -radius, radius * 2, radius * 2)
        m.restore()
      }
    }
    // A press is a soft flash on the button.
    for (const flash of this.flashes) {
      if (flash.age <= 0) continue
      const part = flash.age / 0.8
      blob(flash.x, flash.y, 30 + 70 * part, BLUE, 0.6 * (1 - part) ** 2)
    }
    this.beam(m, blob, lit, breath)
    m.globalCompositeOperation = 'source-over'
    g.imageSmoothingQuality = 'high'
    g.drawImage(mist, left, top, across * COARSE, down * COARSE)

    this.scatter(g, lit, false)
  }

  /** The beam that projects her: soft, wider towards the top, gone before it reaches her chin. */
  private beam(m: CanvasRenderingContext2D, blob: Blob, lit: Lit, breath: number): void {
    const { head, x, y } = lit
    const on = (1 - lit.orb) * (lit.mode === 'off' ? 0.35 : 1) * this.flicker(lit)
    if (on < 0.01) return
    const [top, end] = [y + head * 0.3, y + head * 0.4 + BEAM]
    const flat = (at: number, across: number, down: number, spots: [number, Colour, number][]) => {
      m.save()
      m.translate(x, at)
      m.scale(across, down)
      for (const [radius, tint, alpha] of spots) blob(0, 0, radius, tint, alpha)
      m.restore()
    }
    for (let i = 0; i < 9; i++) {
      const up = i / 8
      const bright = 0.2 * on * (1 - up * 0.45) * (0.85 + breath * 0.3)
      flat(mix(end, top, up), (head * mix(0.1, 0.42, up)) / 30, 0.75, [[34, up > 0.5 ? BLUE : ROSE, bright]])
    }
    flat(end, 1, 0.16, [[head * 0.36, BLUE, 0.75 * on], [head * 0.16, [255, 255, 255], 0.8 * on]])
  }

  /** In flight the same light stretches and thins out. In steps of distance, so that it never piles up. */
  private comet(blob: Blob, lit: Lit, power: number): void {
    const { width: w, time } = lit
    const line: (Spot & { run: number })[] = []
    let run = 0
    let before = this.past(0, time)
    for (let i = 1; i <= 40; i++) {
      const p = this.past((i / 40) * 0.7, time)
      run += Math.hypot(p.x - before.x, p.y - before.y)
      before = p
      line.push({ ...p, run })
    }
    if (run <= w * 0.12) return
    const step = w * 0.09
    const length = Math.min(run, LONGEST)
    let next = step
    for (const p of line) {
      while (next <= p.run && next < length) {
        const part = next / length
        const wave = Math.sin(part * 5 - time * 4) * w * 0.06 * part
        blob(
          p.x + wave * 0.6, p.y + lit.lift + wave, w * (0.6 - part * 0.34),
          BLUE.map((v, i) => mix(v, ROSE[i] ?? v, Math.min(1, part * 1.5))),
          0.13 * Math.min(1, run / w) * (1 - part) ** 1.5 * (0.5 + power * 0.6),
        )
        next += step
      }
    }
  }

  /** The motes on one side of her: they gather when she listens and spread when she speaks. */
  scatter(g: CanvasRenderingContext2D, lit: Lit, front: boolean): void {
    const { time, width: w } = lit
    const { now } = this
    const bright = now.strength * this.flicker(lit)
    for (const mote of this.motes) {
      if (Math.sin(mote.way) > 0 !== front) continue
      const alpha = Math.sin(Math.PI * Math.min(1, mote.out * 0.9 + 0.1))
        * (0.45 + 0.55 * Math.sin(time * (1 + mote.speed) + mote.other * 20)) * bright
      if (alpha < 0.03) continue
      const p = this.past(0.08 + mote.other * 0.5, time)
      const out = w * (0.56 + mote.out * 0.62) * now.reach
      const x = p.x + Math.cos(mote.way) * out
      const y = p.y + lit.lift + w * 0.06 + Math.sin(mote.way) * out * 0.55 - Math.sin(time * 0.8 + mote.other * 9) * w * 0.05
      // Not on her face, where they would look like dirt
      if (front && Math.hypot((x - lit.x) / (w * 0.5), (y - lit.y - lit.lift) / (w * 0.39)) < 1) continue
      const size = mote.size * Math.max(0.8, w / 130)
      g.fillStyle = `rgba(${rgb(mote.other > 0.5 ? ROSE : BLUE)},${alpha * 0.28})`
      g.beginPath()
      g.arc(x, y, size * 2.6, 0, TURN)
      g.fill()
      g.fillStyle = `rgba(240,252,255,${alpha})`
      g.beginPath()
      g.arc(x, y, size * 0.7, 0, TURN)
      g.fill()
    }
  }
}
