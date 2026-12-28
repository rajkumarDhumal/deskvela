import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'

/** Two screens side by side, the second one larger and enlarged by half. */
const SCREENS = [
  { x: 0, y: 0, width: 1920, height: 1032, scale: 1, game: false },
  { x: 1920, y: 0, width: 2560, height: 1392, scale: 1.5, game: false },
]
let pointer: [number, number] = [0, 0]
const went: unknown[] = []
let page: { onmessage: ((event: { data: unknown }) => void) | null } | null = null
vi.mock('@tauri-apps/api/event', () => ({ listen: () => Promise.resolve(() => {}) }))
vi.mock('@tauri-apps/api/core', () => ({
  isTauri: () => true,
  invoke: (command: string, given?: { x: number | null }) => {
    if (command === 'overlay_pointer') return Promise.resolve(pointer)
    if (command !== 'overlay_place') return Promise.resolve(null)
    went.push(given?.x)
    return Promise.resolve(SCREENS[(given?.x ?? 0) >= 1920 ? 1 : 0])
  },
}))
const { Overlay } = await import('./Overlay')
const { START } = await import('../luna')

const settled = () => act(async () => { for (let i = 0; i < 8; i++) await Promise.resolve() })
const home = () => JSON.parse(localStorage.getItem('home of luna') ?? 'null')
const luna = () => screen.getByLabelText(/Show or hide usage/)
const drag = (type: 'pointerDown' | 'pointerMove' | 'pointerUp', clientX: number, clientY: number) => {
  // jsdom has no pointer events with a place, so a mouse event with that name is sent.
  const name = type.toLowerCase()
  act(() => void luna().dispatchEvent(new MouseEvent(name, { bubbles: true, clientX, clientY })))
}

beforeEach(async () => {
  localStorage.clear()
  went.length = 0
  vi.stubGlobal('BroadcastChannel', class {
    onmessage: ((event: { data: unknown }) => void) | null = null
    constructor() {
      // eslint-disable-next-line @typescript-eslint/no-this-alias
      page = this
    }
    postMessage() {}
    close() {}
  })
  vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {}, removeEventListener() {} }))
  HTMLCanvasElement.prototype.getContext = (() => null) as typeof HTMLCanvasElement.prototype.getContext
  HTMLElement.prototype.setPointerCapture = () => {}
  render(<Overlay />)
  await settled()
})
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

test('she follows the mouse to the other screen, and stays where she is dropped', async () => {
  went.length = 0
  drag('pointerDown', 500, 500)
  pointer = [3200, 696]
  drag('pointerMove', 3200, 696) // outside her window, which covers only the first screen
  await settled()
  expect(went).toEqual([3200])
  drag('pointerUp', 853, 464)
  await settled()
  expect(home().screen).toEqual({ x: 3200, y: 696 })
  expect(home().across).toBeCloseTo(0.5, 1) // the middle of the second screen, not its edge
  fireEvent(luna(), new MouseEvent('lostpointercapture', { bubbles: true })) // comes after every drag
  await settled()
  expect(home().screen).toEqual({ x: 3200, y: 696 })
})

test('she also arrives if the mouse is let go before she could follow', async () => {
  drag('pointerDown', 500, 500)
  drag('pointerMove', 600, 500)
  pointer = [4000, 300]
  drag('pointerUp', 4000, 300)
  await settled()
  expect(home().screen).toEqual({ x: 4000, y: 300 })
  expect(home().across).toBeGreaterThan(0.6)
})

const tell = async (change: object) => {
  const state = { ...START, backend: 'ready', voice: 'on', learned: true, ...change }
  act(() => page?.onmessage?.({ data: { type: 'state', state } }))
  await settled()
}

test('she goes where she is sent and stays there, but starts on the laptop', async () => {
  expect(went).toEqual([null]) // the main screen
  const go = { id: 'm', tool: 'move_yourself', summary: 'Go to the monitor', state: 'done', area: [1920, 0, 4480, 1440] }
  await tell({})
  await tell({ phase: 'tool', step: go })
  await tell({ step: go })
  expect(went.at(-1)).toBe(3200)
  // Dragged back later: the old step does not send her there again.
  drag('pointerDown', 500, 400)
  pointer = [600, 400]
  drag('pointerMove', -10, 400)
  await settled()
  drag('pointerUp', 600, 400)
  await settled()
  await tell({ step: go, hearing: true })
  expect(went.at(-1)).toBe(600)
  cleanup()
  went.length = 0
  render(<Overlay />)
  await settled()
  expect(went).toEqual([null])
})

test('with a face she flies out over the edge first, and then her window follows', async () => {
  const go = { id: 'n', tool: 'move_yourself', summary: 'Go to the monitor', state: 'done', area: [1920, 0, 4480, 1440] }
  cleanup()
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} })) // she may move
  render(<Overlay />)
  await settled()
  await tell({ look: 'face' })
  await tell({ look: 'face', phase: 'tool', step: go })
  expect(went.at(-1)).toBeNull() // still on the laptop
  await waitFor(() => expect(went.at(-1)).toBe(3200), { timeout: 4000 })
})

test('she goes to a place on the screen, a bit further, and beside the mouse', async () => {
  const send = async (id: string, to: object, area?: number[]) => {
    await tell({ step: { id, tool: 'move_yourself', summary: 'Go', state: 'done', to, area } })
  }
  const screen = [0, 0, 1707, 1067]
  await tell({})
  await send('a', { place: 'top_left' }, screen)
  expect(home()).toMatchObject({ across: 0, down: 0 })
  await send('b', { step: 'right' })
  const once = home().across
  expect(once).toBeGreaterThan(0)
  expect(home().down).toBe(0)
  await send('c', { step: 'right', far: true })
  expect(home().across).toBeGreaterThan(2 * once)
  await send('d', { step: 'up', far: true })
  expect(home().down).toBe(0) // never out of the screen
  await send('e', { place: 'bottom_right' }, screen)
  expect(home()).toMatchObject({ across: 1, down: 1 })
  await send('f', { near: true }, [400, 300, 428, 328])
  expect(home().across).toBeLessThan(0.6)
  expect(home().down).toBeLessThan(0.6)
})
