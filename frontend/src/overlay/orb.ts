import { between, mix, TURN, type Spot } from './figure'
import { BLUE, rgb, ROSE } from './light'

/** How far a movement is between two points, 0 to 1, starting and ending softly. */
export const ease = (from: number, to: number, at: number) => {
  const u = between(0, (at - from) / (to - from), 1)
  return u * u * u * (u * (u * 6 - 15) + 10)
}

export const BALL = 30 // the radius of the ball, whatever size her head has
const [blue, rose] = [rgb(BLUE), rgb(ROSE)]

export interface Ball {
  fold: number // 0 her head, 1 the ball
  width: number // of her head
  radius: number // of her body now
  size: number // of her head now, compared with its full size
  time: number
  pace: number
  still: boolean
}

type Curve = readonly [number, number, number, number, number, number]
/** Her eyes, smile and brows as lines on her face, and where each lies on the ring: its middle and its direction. */
const LINES: readonly { on: Curve; ring: readonly [number, number]; colour: string; bright: number; shown: number }[] = [
  { on: [-318, 44, -196, -46, -84, 128], ring: [-2.36, 1], colour: '240,250,255', bright: 1, shown: 1 },
  { on: [318, 44, 196, -46, 84, 128], ring: [-0.79, -1], colour: '240,250,255', bright: 1, shown: 0.75 },
  { on: [-60, 222, 0, 276, 60, 222], ring: [1.57, -1], colour: '196,228,255', bright: 0.85, shown: 0.55 },
  { on: [-268, -52, -184, -108, -116, -56], ring: [-1.9, 1], colour: rose, bright: 0.55, shown: 1 },
  { on: [268, -52, 184, -108, 116, -56], ring: [-1.24, -1], colour: rose, bright: 0.55, shown: 1 },
]
const POINTS = 60
const RIBBON = 22
const LONGEST = 300 // of the ribbon, which ends before the paper does

const disc = (g: CanvasRenderingContext2D, x: number, y: number, radius: number) => {
  g.beginPath()
  g.arc(x, y, radius, 0, TURN)
  g.fill()
}
const spark = (g: CanvasRenderingContext2D, x: number, y: number, radius: number, stops: [number, string][]) => {
  const soft = g.createRadialGradient(x, y, 0, x, y, radius)
  for (const [at, colour] of stops) soft.addColorStop(at, colour)
  g.fillStyle = soft
  disc(g, x, y, radius)
}

/** The ball of light that Luna becomes when she travels or works. Her head rounds and draws in until it is the ball, and the
 *  lines of her face flow into its ring. When something is done, the ring fills like a moon. After "Luna in use". */
export class Orb {
  private phase = 0
  private full = 0 // of the moon
  done = false

  move(dt: number, { fold, pace, still }: Ball): void {
    this.full = mix(this.full, this.done ? 1 : 0, still ? 1 : 1 - Math.exp(-dt * 7))
    if (!still) this.phase += dt * (4 + pace / 260) * ease(0.3, 0.9, fold)
  }

  /** What she draws behind her in flight. `past` tells where she was some seconds ago. */
  ribbon(g: CanvasRenderingContext2D, { fold, radius, time }: Ball, past: (ago: number) => Spot): void {
    if (fold < 0.6) return
    const line: Spot[] = []
    let run = 0
    for (let i = 0; i <= RIBBON; i++) {
      const p = past((0.34 * i) / RIBBON)
      const before = line.at(-1) ?? p
      run += Math.hypot(p.x - before.x, p.y - before.y)
      if (run > LONGEST) break
      line.push(p)
    }
    const [head, tail] = [line[0], line.at(-1)]
    if (!head || !tail || Math.hypot(head.x - tail.x, head.y - tail.y) < 24) return
    const last = line.length - 1
    const edges: [Spot[], Spot[]] = [[], []]
    line.forEach((p, i) => {
      const [a, b] = [line[Math.min(last, i + 1)] ?? p, line[Math.max(0, i - 1)] ?? p]
      const across = Math.atan2(b.y - a.y, b.x - a.x) + Math.PI / 2
      const wide = radius * 0.66 * (1 - i / last) * (1 + 0.12 * Math.sin((last - i) * 0.8 - time * 12))
      edges[0].push({ x: p.x + Math.cos(across) * wide, y: p.y + Math.sin(across) * wide })
      edges[1].unshift({ x: p.x - Math.cos(across) * wide, y: p.y - Math.sin(across) * wide })
    })
    const fade = g.createLinearGradient(tail.x, tail.y, head.x, head.y)
    fade.addColorStop(0, `rgba(${rose},0)`)
    fade.addColorStop(0.55, `rgba(${rose},.3)`)
    fade.addColorStop(1, `rgba(${blue},.7)`)
    g.fillStyle = fade
    g.beginPath()
    for (const { x, y } of edges.flat()) g.lineTo(x, y)
    g.closePath()
    g.fill()
  }

  aura(g: CanvasRenderingContext2D, { fold, radius }: Ball): void {
    const out = radius * mix(1.5, 3, ease(0.12, 0.98, fold))
    const soft = g.createRadialGradient(0, 0, radius * 0.5, 0, 0, out)
    soft.addColorStop(0, `rgba(${blue},${0.5 * ease(0, 0.5, fold)})`)
    soft.addColorStop(1, `rgba(${blue},0)`)
    g.fillStyle = soft
    disc(g, 0, 0, out)
  }

  /** Her head turning into dark glass, at exactly her size. */
  glass(g: CanvasRenderingContext2D, { fold, radius }: Ball): void {
    const shown = ease(0.3, 0.74, fold)
    if (shown < 0.01) return
    g.save()
    g.globalAlpha = shown
    const body = g.createLinearGradient(0, -radius, 0, radius)
    body.addColorStop(0, '#22364a')
    body.addColorStop(1, '#070d16')
    g.shadowColor = 'rgba(0,0,0,.5)'
    g.shadowBlur = 22
    g.shadowOffsetY = 8
    g.fillStyle = body
    disc(g, 0, 0, radius * 0.985)
    g.restore()
  }

  /** Everything in front of the glass: its edge, the light that runs round it, the ring and the moon. */
  lines(g: CanvasRenderingContext2D, ball: Ball): void {
    const { fold, radius, width, size, time, still } = ball
    const rim = ease(0.3, 0.74, fold)
    if (rim > 0.01) {
      const edge = g.createRadialGradient(0, 0, radius * 0.6, 0, 0, radius)
      edge.addColorStop(0, `rgba(${blue},0)`)
      edge.addColorStop(0.8, `rgba(${blue},${0.28 * rim})`)
      edge.addColorStop(1, `rgba(235,248,255,${0.8 * rim})`)
      g.fillStyle = edge
      disc(g, 0, 0, radius)
    }
    g.save()
    g.globalCompositeOperation = 'lighter'
    g.lineCap = g.lineJoin = 'round'
    if (!still) this.swirl(g, ball)
    const unit = radius / 17
    const moon = this.full * ease(0.62, 0.95, fold)
    if (moon > 0.01) this.moon(g, radius, unit, moon, time, still)

    // Each line bends into its own stretch of the ring, and they lengthen until they meet.
    const { phase } = this
    const go = ease(0.1, 0.72, fold)
    const late = ease(0.55, 1, go)
    const turn = go * 2.6
    const span = mix(0.72, 3.14, late)
    const scale = (width / 984) * size
    const seen = ease(0, 0.2, fold) * (1 - moon)
    LINES.forEach(({ on, ring, colour, bright, shown }, n) => {
      const alpha = bright * seen * mix(1, shown, late)
      if (alpha < 0.01) return
      const own = ease(n * 0.02, 0.7 + n * 0.04, go)
      // Both ends are turned together, so a line never folds over itself.
      const bend = turn * (1 - own) * 0.55
      g.beginPath()
      for (let i = 0; i <= POINTS; i++) {
        const u = i / POINTS
        const m = 1 - u
        const way = ring[0] + ring[1] * (u * 2 - 1) * span + turn + phase * (0.5 + n * 0.14) * late - bend
        const out = (10.6 + late * (1 - moon) * Math.sin(u * TURN * 3 + phase + n * 1.9) * (0.35 + n * 0.55)) * unit
        const x = 0.97 * (m * m * on[0] + 2 * m * u * on[2] + u * u * on[4]) * scale
        const y = (m * m * on[1] + 2 * m * u * on[3] + u * u * on[5]) * scale
        g.lineTo(mix(x, Math.cos(way) * out, own), mix(y, Math.sin(way) * out, own))
      }
      const thick = mix(width * 0.0125, n === 0 ? 2.5 : 1.5, own)
      for (const [wide, soft] of [[9, 0.035], [5.4, 0.06], [2.8, 0.13]] as const) {
        g.strokeStyle = `rgba(${n >= 3 ? rose : blue},${alpha * soft})`
        g.lineWidth = thick * wide
        g.stroke()
      }
      g.strokeStyle = `rgba(${colour},${alpha})`
      g.lineWidth = thick
      g.stroke()
    })
    const runner = ease(0.75, 1, fold) * (1 - this.full)
    for (let i = 0; runner > 0.02 && i < 9; i++) {
      const way = phase * 1.5 - i * 0.2
      g.fillStyle = `rgba(255,255,255,${(0.9 - i * 0.1) * runner})`
      disc(g, Math.cos(way) * 10.5 * unit, Math.sin(way) * 10.5 * unit, (1.8 - i * 0.14) * unit)
    }
    g.restore()
  }

  /** While she changes, light runs round her edge and draws loose sparks along with it. */
  private swirl(g: CanvasRenderingContext2D, { fold, radius }: Ball): void {
    const half = Math.sin(Math.PI * fold)
    if (half < 0.02) return
    const from = fold * 7.5
    for (let i = 0; i < 26; i++) {
      const way = from - i * 0.1
      const colour = i < 5 ? '255,255,255' : i % 2 ? rose : blue
      spark(g, Math.cos(way) * radius * 0.98, Math.sin(way) * radius * 0.98, radius * 0.15 * (1 - i / 34), [
        [0, `rgba(${colour},${half * (1 - i / 26) ** 1.6 * 0.5})`], [1, `rgba(${blue},0)`],
      ])
    }
    for (let i = 0; i < 24; i++) {
      const [one, two] = [(i * 0.618) % 1, (i * 0.383 + 0.2) % 1]
      const way = i * 2.399 + from * 0.5 + two
      const out = radius * mix(1.35 + two * 0.75, 1, ease(one * 0.3, 0.7 + one * 0.3, fold))
      const alpha = half * (0.25 + 0.6 * two)
      spark(g, Math.cos(way) * out, Math.sin(way) * out, 2.6 + one * 5.4, [
        [0, `rgba(245,251,255,${alpha})`], [0.35, `rgba(${i % 3 ? blue : rose},${alpha * 0.5})`], [1, `rgba(${blue},0)`],
      ])
    }
  }

  /** The ring fills with light the way a moon waxes: done. */
  private moon(g: CanvasRenderingContext2D, radius: number, unit: number, full: number, time: number, still: boolean): void {
    const grown = ease(0.05, 1, full)
    const soft = g.createRadialGradient(-3 * unit, unit, 0, -3 * unit, unit, 16 * unit)
    soft.addColorStop(0, `rgba(${blue},${0.42 * full})`)
    soft.addColorStop(1, `rgba(${blue},0)`)
    g.fillStyle = soft
    disc(g, 0, 0, radius)
    g.save()
    g.rotate(-0.12 + (still ? 0 : Math.sin(time * 1.6) * 0.09))
    g.globalAlpha = ease(0, 0.35, full)
    g.beginPath()
    g.arc(-1.1 * unit * grown, 0.5 * unit * grown, 10.6 * unit, 0, TURN)
    g.clip()
    const light = g.createLinearGradient(-10 * unit, -8 * unit, 8 * unit, 10 * unit)
    light.addColorStop(0, '#ffffff')
    light.addColorStop(0.5, '#dff2ff')
    light.addColorStop(1, `rgb(${rose})`)
    g.fillStyle = light
    g.beginPath()
    g.rect(-16 * unit, -16 * unit, 32 * unit, 32 * unit)
    g.arc(3.9 * grown * unit, -2.2 * grown * unit, mix(9.6, 8.9, grown) * unit, 0, TURN, true)
    g.fill('evenodd')
    g.restore()
    const twinkle = still ? 1 : 0.7 + 0.3 * Math.sin(time * 4)
    spark(g, 5.2 * unit, -3.2 * unit, 3.6 * unit * twinkle, [
      [0, `rgba(255,255,255,${grown})`], [0.3, `rgba(${rose},${0.7 * grown})`], [1, `rgba(${rose},0)`],
    ])
  }
}
