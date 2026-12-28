import { between, type Spot } from './figure'

/** How long a flight takes, in seconds: slow enough to follow with the eyes, also over a whole screen. */
export const lasts = (far: number) => between(0.75, 0.55 + far / 1500, 1.9)
const ARC = 0.07 // how much a flight bends upwards, as a share of its length
const HIGHEST = 70

/** One flight. It starts with the speed she has and slows down where it ends, or leaves the screen at full speed. */
export class Leg {
  private gone = 0
  private readonly time: number
  private readonly far: number

  constructor(private readonly from: Spot, readonly to: Spot, private readonly speed: Spot = { x: 0, y: 0 }, private readonly leaves = false, slower = 1) {
    this.far = Math.hypot(to.x - from.x, to.y - from.y)
    this.time = lasts(this.far) * (leaves ? 0.8 : slower)
  }

  get over(): boolean {
    return this.gone >= this.time
  }

  /** Where she is after this much more time. */
  move(dt: number): Spot {
    this.gone = Math.min(this.time, this.gone + dt)
    const p = this.gone / this.time
    const along = (from: number, to: number, speed: number) => {
      const end = this.leaves ? 2 * (to - from) : 0
      return from + (3 * p * p - 2 * p ** 3) * (to - from) + (p - 2 * p * p + p ** 3) * speed * this.time + (p ** 3 - p * p) * end
    }
    const bend = this.leaves ? 0 : Math.min(HIGHEST, this.far * ARC) * (4 * p * (1 - p)) ** 2
    return { x: along(this.from.x, this.to.x, this.speed.x), y: along(this.from.y, this.to.y, this.speed.y) - bend }
  }
}

export interface Screen { x: number; y: number; width: number; height: number; scale: number }
/** Where her way crosses the edge of a screen, in real pixels, and the direction it has there. */
export interface Crossing { at: Spot; way: Spot }
const OUT = 70 // how far beyond the edge she is out of sight
const NEAR = 80 // nothing but the taskbar is so close outside of the part she can use

/** Her way from one screen to a point on another one, or null if the point is on the same screen. */
export function crossing(screen: Screen, from: Spot, to: Spot): Crossing | null {
  const near = NEAR * screen.scale
  const [right, bottom] = [screen.x + screen.width, screen.y + screen.height]
  const across = to.x < screen.x - near ? -1 : to.x > right + near ? 1 : 0
  const down = to.y < screen.y - near ? -1 : to.y > bottom + near ? 1 : 0
  if (across) {
    const x = across < 0 ? screen.x : right
    const y = from.y + (to.y - from.y) * ((x - from.x) / (to.x - from.x))
    return { at: { x, y: between(screen.y, y, bottom) }, way: { x: across, y: 0 } }
  }
  if (!down) return null
  const y = down < 0 ? screen.y : bottom
  const x = from.x + (to.x - from.x) * ((y - from.y) / (to.y - from.y))
  return { at: { x: between(screen.x, x, right), y }, way: { x: 0, y: down } }
}

/** The point beside a screen where she leaves it, or where she comes in, in its own measure. */
export function beside(screen: Screen, { at, way }: Crossing, comes: boolean): Spot {
  const [width, height] = [screen.width / screen.scale, screen.height / screen.scale]
  const side = (to: number, value: number, size: number) =>
    to === 0 ? between(OUT, value, size - OUT) : (to > 0) === comes ? -OUT : size + OUT
  return {
    x: side(way.x, (at.x - screen.x) / screen.scale, width),
    y: side(way.y, (at.y - screen.y) / screen.scale, height),
  }
}
