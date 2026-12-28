import { expect, test } from 'vitest'
import { moodOf } from './mood'

test.each([
  ['Haha, you wish.', 'laugh'],
  ['Hehehe.', 'laugh'],
  ['I love it when you say please.', 'love'],
  ['That’s sweet of you.', 'love'],
  ['Wow, you finished all of it.', 'wow'],
  ['Behave, or I close your tabs.', 'playful'],
  ['Done 😉', 'playful'],
])('%s', (text, mood) => expect(moodOf(text)).toBe(mood))

test.each(['Steam is open.', 'The header has a glove icon.', 'He is not here.', 'Ha.', ''])('nothing special: %s', (text) =>
  expect(moodOf(text)).toBeNull())
