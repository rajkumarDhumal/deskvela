/** The words as they are shown: without the signs that only format a text. */
export const plainWords = (text: string) =>
  text.replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/^\s*(?:#{1,6}|[-+>])\s+/gm, '').replace(/[*`~|]|(?<!\w)_|_(?!\w)/g, '')
    .split(/\s+/).filter(Boolean)

/** About how long a word takes to say. Numbers are written shorter than they are said. */
const length = (word: string) => 1.5 + word.replace(/[^\p{L}]/gu, '').length + 3 * word.replace(/\D/g, '').length

const SILENT = 0.08

/** Which word is being said after this many seconds. The speech model does not tell, so the words share
 *  the time in which something can be heard. Pauses therefore do not move it on. `loudness` is what
 *  each 1/20 of a second has. */
export function wordAt(words: string[], loudness: number[], seconds: number): number {
  if (!words.length || seconds < 0) return -1
  const heard = (until: number) => loudness.slice(0, Math.max(0, until)).filter((level) => level > SILENT).length
  const all = heard(loudness.length)
  if (!all) return -1
  const share = heard(Math.floor(seconds * 20)) / all
  const total = words.reduce((sum, word) => sum + length(word), 0)
  let passed = 0
  const at = words.findIndex((word) => (passed += length(word)) / total > share)
  return at < 0 ? words.length - 1 : at
}
