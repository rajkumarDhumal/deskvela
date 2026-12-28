import { expect, test } from 'vitest'
import type { Action } from './api'
import { boardWish, sourcesOf, workOf } from './board'
import { begins, headline, parts, wordsOf } from './overlay/fulltext'

test.each([
  ['show it', 'show'], ['Luna, show me the full answer.', 'show'], ['Can you show that, please?', 'show'],
  ['close it', 'close'], ['Hide the panel', 'close'],
  ['show me the weather', null], ['close Steam', null], ['show it to Priya', null], ['close it and open Steam', null],
])('%s is a wish for the board: %s', (text, wish) => expect(boardWish(text)).toBe(wish))

test('only pages she reads get a pop-up', () => {
  const page = { title: 'Voices', site: 'example.org', lines: ['a'], marked: [0], read: true }
  const steps: Action[] = [
    { id: '1', tool: 'open_page', state: 'done', summary: 'Open example.org', pages: [page] },
    { id: '2', tool: 'read_page', state: 'running', summary: 'Read b.org' },
    { id: '3', tool: 'read_page', state: 'failed', summary: 'Read c.org' },
    { id: '4', tool: 'click', state: 'running', summary: 'Click' },
  ]
  expect(sourcesOf(steps, false)).toEqual([])
  expect(sourcesOf(steps, true)).toEqual([
    { id: '1', ...page },
    { id: '2', title: 'Read b.org', site: '', lines: [], marked: [], read: false },
  ])
})

test('research has a pop-up for each page, also without Developer mode', () => {
  const page = (site: string, read: boolean) => ({ title: site, site, lines: [], marked: [], read })
  const step: Action = { id: '5', tool: 'read_together', state: 'running', summary: 'Read', pages: [page('a.org', true), page('b.org', false)] }
  expect(sourcesOf([step], false).map(({ id, read }) => [id, read])).toEqual([['5 0', true], ['5 1', false]])
  expect(sourcesOf([{ ...step, state: 'stopped' }], false).every(({ read }) => read)).toBe(true)
})

test('her own plan looks like the work of Claude Code', () => {
  const step = (text: string, state: 'todo' | 'doing' | 'done') => ({ text, state, note: '' })
  const steps = [step('a', 'done'), step('b', 'done'), step('c', 'doing'), step('d', 'todo'), step('e', 'todo')]
  const work = workOf({ id: 1, conversation_id: 'x', goal: 'Sort files', steps, state: 'active' })
  expect(work.percent).toBe(40)
  expect(work.steps.map((s) => s.text + s.state)).toEqual(['bdone', 'cnow', 'dqueued', 'equeued'])
})

const TEXT = '## Result\nThe build **works**. It took long.\n\n- first\n- second\n\n```ts\nconst a = 1\n```\nThe build is saved.'

test('an answer is taken apart into words and code', () => {
  const all = parts(TEXT)
  expect(all.map((p) => p.kind)).toEqual(['words', 'words', 'words', 'words', 'code', 'words'])
  expect(all[4]).toEqual({ kind: 'code', language: 'ts', text: 'const a = 1' })
  expect(all[5]).toMatchObject({ from: 9, words: ['The', 'build', 'is', 'saved.'] })
})

test('the sentence she says is found in the whole answer', () => {
  const words = wordsOf(parts(TEXT))
  expect(begins(words, ['It', 'took', 'long.'])).toBe(4)
  expect(begins(words, ['The', 'build', 'is', 'saved.'], 4)).toBe(9)
  expect(begins(words, ['Something', 'else'])).toBe(-1)
})

test('the big line is the first sentence', () => {
  expect(headline('**Done.** The page works now. More.')).toBe('Done. The page works now.')
  expect(headline(TEXT)).toBe('The build works.')
  expect(headline('a '.repeat(200)).length).toBeLessThanOrEqual(130)
})
