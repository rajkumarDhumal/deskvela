import { beforeEach, describe, expect, test } from 'vitest'
import { START, type LunaState } from '../luna'
import { Director, spotIn, spotNear, spotBeside } from './director'

let director: Director
let state: LunaState
const ready: Partial<LunaState> = { backend: 'ready', voice: 'on', learned: true }
const tell = (change: Partial<LunaState>, now: number) => {
  state = { ...state, ...change }
  director.update(state, now)
  return director.view(now)
}
const step = (state: string, tool = 'click') => ({
  id: 'a', tool, summary: 'Click “Send”', state, area: [10, 10, 90, 50] as [number, number, number, number],
})

beforeEach(() => {
  director = new Director()
  state = START
  tell(ready, 0)
})

test('shows what the microphone does', () => {
  expect(director.view(0).mode).toBe('ready')
  expect(tell({ hearing: true }, 1).mode).toBe('hearing')
  expect(tell({ hearing: false, open: true }, 2).mode).toBe('open')
  expect(tell({ voice: 'starting', open: false }, 3).mode).toBe('starting')
  expect(tell({ voice: 'off' }, 4).mode).toBe('off')
  expect(tell({ backend: 'failed' }, 5).mode).toBe('problem')
})

test('repeats the request, then counts the seconds', () => {
  const heard = tell({ phase: 'waiting', question: 'send that reply' }, 1000)
  expect([heard.mode, heard.say, heard.stop]).toEqual(['thinking', '“send that reply”', true])
  expect(director.view(9000).say).toBe('Thinking · 8 s')
})

test('goes to a step, clicks, and stays until the click was seen', () => {
  tell({ phase: 'tool', step: step('running') }, 1000)
  expect(director.view(1000)).toMatchObject({ mode: 'acting', area: [10, 10, 90, 50], stop: true, clicks: 0 })
  const after = tell({ phase: 'thinking', step: step('done') }, 1500)
  expect(after).toMatchObject({ mode: 'acting', area: [10, 10, 90, 50], clicks: 1 })
  expect(director.view(3000)).toMatchObject({ mode: 'thinking', area: [10, 10, 90, 50] })
})

test('stays where she works while she thinks, and goes home when she speaks', () => {
  const field: [number, number, number, number] = [100, 500, 700, 540]
  const look = (state: string) => ({ id: 'l', tool: 'read_window', summary: 'Read', state, area: [0, 0, 800, 600] as typeof field })
  const type = (id: string, state: string) => ({ id, tool: 'type_text', summary: 'Type', state, area: field })
  tell({ phase: 'waiting', question: 'type hello' }, 0)
  expect(director.view(100).area).toBeNull()
  tell({ phase: 'tool', step: type('t', 'running') }, 1000)
  tell({ phase: 'thinking', step: type('t', 'done') }, 1500)
  const places = [2000, 4000, 9000].map((now) => director.view(now).area)
  places.push(tell({ phase: 'tool', step: look('running') }, 9100).area) // the field is in this window
  places.push(tell({ phase: 'thinking', step: look('done') }, 9500).area, director.view(12_000).area)
  expect(places).toEqual(Array(6).fill(field))
  expect(tell({ phase: 'writing', saying: { text: 'Done.', loudness: [1] } }, 13_000).area).toBeNull()
  tell({ phase: 'idle', saying: null }, 14_000)
  expect(tell({ phase: 'waiting' }, 20_000).area).toBeNull()
})

test('points at something with a frame until she has spoken about it', () => {
  const area: [number, number, number, number] = [100, 500, 700, 540]
  const point = (state: string) => ({ id: 'p', tool: 'show_on_screen', summary: 'Point', state, ...(state === 'done' && { area }) })
  tell({ phase: 'waiting', question: 'where is it?' }, 0)
  tell({ phase: 'tool', step: point('running') }, 1000)
  expect(tell({ phase: 'thinking', step: point('done') }, 1200)).toMatchObject({ area, frame: area })
  expect(tell({ phase: 'writing', saying: { text: 'Right here.', loudness: [1] } }, 9000)).toMatchObject({ mode: 'speaking', frame: area })
  tell({ phase: 'idle', saying: null }, 12_000)
  expect(director.view(15_000).frame).toEqual(area)
  expect(director.view(18_000)).toMatchObject({ area: null })
  expect(director.view(18_000).frame).toBeUndefined()
})

test('guides: the frame stays until the click, and she says what to click', () => {
  const area: [number, number, number, number] = [100, 500, 140, 520]
  const guide = (state: string, where?: typeof area) => ({ id: 'g', tool: 'guide_step', summary: 'Show you where to click: “File”', state, ...(where && { area: where }) })
  tell({ phase: 'tool', step: guide('running') }, 0)
  expect(tell({ step: guide('running', area) }, 100)).toMatchObject({ mode: 'open', frame: area, say: 'Show you where to click: “File”' })
  expect(director.view(100_000).frame).toEqual(area)
  expect(tell({ step: guide('done', area), phase: 'thinking' }, 101_000).frame).toBeUndefined()
})

test('she sits beside what she points at, never on it', () => {
  const screen = { x: 0, width: 1920 }
  expect(spotBeside([100, 500, 140, 520], 1, screen)).toEqual([260, 510])
  expect(spotBeside([1800, 500, 1900, 520], 1, screen)).toEqual([1680, 510])
})

test('does not point any more once something else is asked', () => {
  const area: [number, number, number, number] = [100, 500, 700, 540]
  tell({ phase: 'waiting' }, 0)
  tell({ phase: 'thinking', step: { id: 'p', tool: 'show_on_screen', summary: 'Point', state: 'done', area } }, 1000)
  tell({ phase: 'idle' }, 2000)
  expect(director.view(2100).frame).toEqual(area)
  expect(tell({ phase: 'waiting', question: 'thanks' }, 3000).frame).toBeUndefined()
})

test('a failed click makes no burst', () => {
  tell({ phase: 'tool', step: step('running') }, 1000)
  expect(tell({ phase: 'thinking', step: step('failed') }, 1500).clicks).toBe(0)
})

test('a question comes before everything else', () => {
  const ask = { id: 'a', title: 'Delete old.txt?', detail: '', yes: 'Yes, delete', aloud: true }
  const view = tell({ ask, phase: 'approval', hearing: true, saying: { text: 'Delete it?', loudness: [1] } }, 1)
  expect([view.mode, view.ask]).toEqual(['asking', ask])
})

test('says when Windows asks something, also while it works', () => {
  expect(tell({ phase: 'tool', step: step('running'), permission: true }, 1)).toMatchObject({ mode: 'asking', ask: null, stop: true })
  expect(director.view(1).say).toContain('Only you can answer')
  expect(tell({ permission: false }, 2).mode).toBe('acting')
})

test('keeps speaking between two sentences, and says who wrote it', () => {
  tell({ saying: { text: 'It is Thursday.', loudness: [1] }, writer: 'Claude' }, 1000)
  expect(director.view(1000)).toMatchObject({ mode: 'speaking', say: 'It is Thursday. · Claude' })
  expect(tell({ saying: null }, 2000).mode).toBe('speaking')
  expect(director.view(2700).mode).toBe('ready')
})

test('the tick waits until she has finished speaking', () => {
  tell({ phase: 'writing', saying: { text: 'Sent.', loudness: [1] } }, 1000)
  const done = { id: 1, mode: 'done' as const, say: 'Done.' }
  expect(tell({ phase: 'idle', moment: done }, 1500).mode).toBe('speaking')
  tell({ saying: null }, 5000)
  expect(director.view(5700)).toMatchObject({ mode: 'done', say: 'Done.' })
  expect(director.view(8000).mode).toBe('ready')
})

test('stopping shows at once, and the next request ends it', () => {
  tell({ phase: 'tool', step: step('running') }, 1000)
  const stopped = { id: 1, mode: 'stopped' as const, say: 'Stopped.' }
  expect(tell({ phase: 'idle', moment: stopped, step: step('stopped') }, 1100).mode).toBe('stopped')
  expect(tell({ phase: 'waiting', question: 'again' }, 1300).mode).toBe('thinking')
})

test('what happened before her window opened is not shown', () => {
  const late = new Director()
  late.update({ ...START, ...ready, moment: { id: 3, mode: 'problem', say: 'Old.' } }, 0)
  expect(late.view(0).mode).toBe('ready')
})

test('sits on a button, at the end of a text field, and on the title bar of a window', () => {
  expect(spotIn([100, 100, 180, 140], 1)).toEqual([140, 120])
  expect(spotIn([100, 100, 700, 140], 1)).toEqual([674, 120])
  expect(spotIn([0, 0, 800, 600], 1.5)).toEqual([400, 27])
})

describe('with a face she sits beside what she works on', () => {
  const screen = { x: 0, y: 0, width: 1920, height: 1080 }
  test('left of a button, and right of it at the edge', () => {
    expect(spotNear([1000, 500, 1100, 540], 1, screen)).toEqual([932, 520])
    expect(spotNear([10, 500, 110, 540], 1, screen)).toEqual([178, 520])
  })
  test('right of a window, and in the corner of one that fills the screen', () => {
    expect(spotNear([100, 100, 900, 800], 1, screen)).toEqual([968, 140])
    expect(spotNear([0, 0, 1920, 1040], 1, screen)).toEqual([1840, 950])
  })
  test('never over the edge of the screen', () => expect(spotNear([1000, 0, 1100, 20], 1, screen)[1]).toBe(58))
  test('on another screen she goes there first', () => expect(spotNear([2000, 500, 2100, 540], 1, screen)).toEqual([2050, 520]))
})

test('she stays on the screen where she works until her answer is over', () => {
  const page = { ...step('running', 'read_page'), area: [1912, -8, 4488, 1400] as [number, number, number, number] }
  tell({ phase: 'tool', step: page }, 1000)
  tell({ phase: 'thinking', step: { ...page, state: 'done' } }, 2000)
  expect(tell({ phase: 'writing', writing: 'It says yes.' }, 5000)).toMatchObject({ mode: 'speaking', area: null, busyAt: [3200, 696] })
  expect(tell({ phase: 'idle', writing: '', saying: { text: 'It says yes.', loudness: [1] } }, 6000).busyAt).toEqual([3200, 696])
  tell({ saying: null }, 8000)
  expect(director.view(9000).busyAt).toBeNull()
})

test('she can be sent to another screen, which is told once and not a place to work at', () => {
  const go = (state: string, id = 'm') => ({ ...step(state, 'move_yourself'), id })
  const screen = { area: [1920, 0, 4480, 1440] as [number, number, number, number] }
  tell({ phase: 'tool', step: { ...go('running'), area: undefined } }, 1000)
  const there = tell({ step: { ...go('done'), ...screen } }, 1100)
  expect(there).toMatchObject({ area: null, busyAt: null, sent: { id: 'm', area: screen.area, to: {} } })
  expect(tell({ phase: 'idle' }, 9000).sent?.id).toBe('m')
  // Her window was opened later: what is told then is old.
  const late = new Director()
  late.update({ ...state, step: { ...go('done'), ...screen } }, 0)
  expect(late.view(0).sent).toBeNull()
})
