import { describe, expect, test } from 'vitest'
import { beside, crossing, lasts, Leg, type Crossing } from './journey'

describe('a flight', () => {
  const fly = (leg: Leg) => {
    const line = [leg.move(0)]
    while (!leg.over) line.push(leg.move(1 / 60))
    return line
  }
  test('goes evenly from one side to the other, without a jump', () => {
    for (const [from, to] of [[100, 1700], [1700, 100]] as const) {
      const line = fly(new Leg({ x: from, y: 800 }, { x: to, y: 300 }))
      expect(line.length / 60).toBeCloseTo(lasts(Math.hypot(1600, 500)), 1)
      expect(line[0]).toEqual({ x: from, y: 800 })
      expect(line.at(-1)?.x).toBeCloseTo(to)
      expect(line.at(-1)?.y).toBeCloseTo(300)
      const steps = line.slice(1).map((p, i) => (p.x - (line[i]?.x ?? 0)) * Math.sign(to - from))
      expect(Math.min(...steps)).toBeGreaterThan(-0.01) // never back
      expect(Math.max(...steps)).toBeLessThan(26) // of 1600, in one picture
      expect(steps[0]).toBeLessThan(2) // starts softly
      expect(steps.at(-1)).toBeLessThan(2)
    }
  })
  test('can be followed with the eyes, also when it is short', () => {
    expect(lasts(50)).toBe(0.75)
    expect(lasts(1000)).toBeGreaterThan(1.1)
    expect(lasts(9000)).toBe(1.9)
  })
  test('keeps its speed when it is led somewhere else', () => {
    const leg = new Leg({ x: 0, y: 0 }, { x: -500, y: 0 }, { x: 900, y: 0 })
    expect(leg.move(1 / 60).x).toBeGreaterThan(12)
  })
  test('is fastest where it leaves the screen', () => {
    const line = fly(new Leg({ x: 900, y: 500 }, { x: 1990, y: 500 }, undefined, true))
    const steps = line.slice(1).map((p, i) => p.x - (line[i]?.x ?? 0))
    expect(steps.at(-2)).toBeGreaterThan(15)
  })
})

describe('to another screen', () => {
  const laptop = { x: 0, y: 0, width: 1920, height: 1032, scale: 1 }
  const monitor = { x: 1920, y: 0, width: 2560, height: 1392, scale: 1.5 }
  test('she goes out on one side and comes in on the other', () => {
    const there = crossing(laptop, { x: 960, y: 900 }, { x: 3200, y: 600 }) as Crossing
    expect(there.way).toEqual({ x: 1, y: 0 })
    expect(beside(laptop, there, false)).toEqual({ x: 1990, y: expect.closeTo(771, 0) })
    expect(beside(monitor, there, true)).toEqual({ x: -70, y: expect.closeTo(514, 0) })
    const back = crossing(monitor, { x: 3200, y: 600 }, { x: 960, y: 500 }) as Crossing
    expect(back.way).toEqual({ x: -1, y: 0 })
    expect(beside(laptop, back, true).x).toBe(1990)
  })
  test('the taskbar is on the same screen', () => {
    expect(crossing(laptop, { x: 960, y: 900 }, { x: 400, y: 1060 })).toBeNull()
    expect(crossing(laptop, { x: 960, y: 900 }, { x: 400, y: 1500 })?.way).toEqual({ x: 0, y: 1 })
  })
})
