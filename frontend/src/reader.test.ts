import { expect, test } from 'vitest'
import { Reader } from './reader'

function read(text: string, step = 7): string[] {
  const said: string[] = []
  const reader = new Reader((sentence) => said.push(sentence))
  for (let i = 0; i < text.length; i += step) reader.add(text.slice(i, i + step))
  reader.end()
  return said
}

test('says whole sentences as soon as they are complete', () => {
  const text = 'I found two files in your folder. One is 3.5 megabytes, the other is empty.\n\n1. First\n2. Second'
  expect(read(text)).toEqual([
    'I found two files in your folder.',
    'One is 3.5 megabytes, the other is empty.',
    '1. First',
    '2. Second',
  ])
})

test.each([1, 7, 500])('leaves out code and tables, in pieces of %i', (step) => {
  const text = 'Run this:\n```python\nprint("a. b.")\n\n```\nThen look.\n\n| a | b |\n|---|---|\nDone.'
  expect(read(text, step)).toEqual(['Run this:', 'There is code on the screen.', 'Then look.', 'Done.'])
})

test('reads on after a table with sentences and after code in one line', () => {
  const row = '| This is a rather long cell with a sentence. And another one here. | yes |'
  expect(read(`${row}\n\`\`\`pip install x\`\`\`\nThen restart it.`)).toEqual([
    'There is code on the screen.',
    'Then restart it.',
  ])
})

test('stops after a while and says so', () => {
  const said = read('This sentence has about forty letters. '.repeat(60))
  expect(said.length).toBeLessThan(30)
  expect(said.at(-1)).toContain('The rest is on the screen.')
})

test.each([1, 7, 500])('does not cut at "Dr.", in the middle of a clause, or before a closing mark, in pieces of %i', (step) => {
  const text = 'You could ask Mr. Rao or Dr. Smith, e.g. today: both are in. "Shall I call one of them now?" he asked... Fine.'
  expect(read(text, step)).toEqual([
    'You could ask Mr. Rao or Dr. Smith, e.g. today: both are in.',
    '"Shall I call one of them now?"',
    'he asked... Fine.',
  ])
})
