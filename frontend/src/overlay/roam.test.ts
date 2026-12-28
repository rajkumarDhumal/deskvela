import { describe, expect, it } from 'vitest'
import { CLEAR, wander } from './roam'

const room = { left: 100, top: 100, right: 1800, bottom: 900 }
/** The same numbers in every run. */
const numbers = () => {
  let n = 7
  return () => (n = (n * 48271) % 2147483647) / 2147483647
}

describe('floating while idle', () => {
  it('keeps away from the pointer', () => {
    const random = numbers()
    const pointer = { x: 120, y: 500 }
    for (let i = 0; i < 200; i++) {
      const spot = wander(room, pointer, random) ?? { x: NaN, y: NaN }
      expect(Math.hypot(spot.x - pointer.x, spot.y - pointer.y)).toBeGreaterThanOrEqual(CLEAR)
    }
  })

  it('goes anywhere otherwise', () => {
    const random = numbers()
    const spots = Array.from({ length: 200 }, () => wander(room, null, random) ?? { x: NaN, y: NaN })
    expect(spots.some((s) => s.x > 500 && s.x < 1400 && s.y > 300 && s.y < 700)).toBe(true)
    expect(spots.every((s) => s.x >= room.left && s.x <= room.right && s.y >= room.top && s.y <= room.bottom)).toBe(true)
  })

  it('stays where she is if every place is too near the pointer', () => {
    expect(wander({ left: 0, top: 0, right: 100, bottom: 100 }, { x: 50, y: 50 }, numbers())).toBeNull()
  })
})
