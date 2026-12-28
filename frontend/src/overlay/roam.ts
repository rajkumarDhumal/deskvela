/** Where she floats to when there is nothing to do. */
import type { Spot } from './figure'

/** How long she stays at one place, at least and at most. */
export const RESTS_MS = [8_000, 20_000] as const
/** How far from the pointer she stays, so that she is not in the way. */
export const CLEAR = 320

export interface Room { left: number; top: number; right: number; bottom: number }

/** A new place anywhere in the room, but not on top of where the pointer is. Null if there is none. */
export function wander(room: Room, pointer: Spot | null, random: () => number = Math.random): Spot | null {
  const [wide, high] = [Math.max(0, room.right - room.left), Math.max(0, room.bottom - room.top)]
  for (let tries = 0; tries < 20; tries++) {
    const spot = { x: room.left + random() * wide, y: room.top + random() * high }
    if (!pointer || Math.hypot(spot.x - pointer.x, spot.y - pointer.y) >= CLEAR) return spot
  }
  return null
}

export type Why = 'watch' | 'rest' | 'explore'

/** A move with a reason: to watch what the user does, to rest in a corner, or to have a look somewhere. */
export function plan(room: Room, pointer: Spot | null, random: () => number = Math.random): { spot: Spot; why: Why } | null {
  const turn = random()
  if (pointer && turn < 0.45) {
    // Beside the pointer, on the side with more room.
    const side = pointer.x > (room.left + room.right) / 2 ? -1 : 1
    const spot = {
      x: Math.max(room.left, Math.min(room.right, pointer.x + side * (CLEAR + 40))),
      y: Math.max(room.top, Math.min(room.bottom, pointer.y)),
    }
    if (Math.hypot(spot.x - pointer.x, spot.y - pointer.y) >= CLEAR) return { spot, why: 'watch' }
  }
  if (turn > 0.75) {
    const spot = { x: random() < 0.5 ? room.left : room.right, y: random() < 0.5 ? room.top : room.bottom }
    if (!pointer || Math.hypot(spot.x - pointer.x, spot.y - pointer.y) >= CLEAR) return { spot, why: 'rest' }
  }
  const spot = wander(room, pointer, random)
  return spot && { spot, why: 'explore' }
}

/** Where her eyes go, from where she is, when nothing draws them: left, right, up, down and back to the user. */
export function glance(at: Spot, random: () => number = Math.random): Spot | null {
  const ways = [[-600, 0], [600, 0], [0, -500], [0, 500], [-500, -350], [500, 350]] as const
  const way = ways[Math.floor(random() * (ways.length + 3))]
  return way ? { x: at.x + way[0], y: at.y + way[1] } : null
}
