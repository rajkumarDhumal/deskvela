import { expect, test } from 'vitest'
import { plainWords, wordAt } from './words'

test('shows words without the signs that format them', () => {
  expect(plainWords('**Done.** Open `notes_old.txt` or [this](https://x.example)')).toEqual(['Done.', 'Open', 'notes_old.txt', 'or', 'this'])
  expect(plainWords('- One\n# Two')).toEqual(['One', 'Two'])
})

test('goes from the first to the last word, and waits in a pause', () => {
  const words = ['Thursday', 'works.', 'Shall', 'I', 'send', 'it?']
  const loudness = [...Array<number>(20).fill(0.8), ...Array<number>(20).fill(0), ...Array<number>(20).fill(0.8)]
  const at = (seconds: number) => wordAt(words, loudness, seconds)
  expect([at(-0.1), at(0), at(2.95)]).toEqual([-1, 0, 5])
  expect(at(1.1)).toBe(at(1.9))
  const all = Array.from({ length: 60 }, (_, i) => at(i / 20))
  expect(all).toEqual([...all].sort((a, b) => a - b))
  expect(new Set(all).size).toBe(6)
  expect(wordAt([], loudness, 1)).toBe(-1)
  expect(wordAt(words, [0, 0], 0)).toBe(-1)
})
