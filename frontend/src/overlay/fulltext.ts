import { plainWords } from './words'

export type Part =
  | { kind: 'code'; language: string; text: string }
  | { kind: 'words'; from: number; words: string[]; heading: boolean; bullet: boolean } // `from` counts over the whole answer

/** An answer as it is shown in full: code as it is, and everything else as single words. */
export function parts(text: string): Part[] {
  const found: Part[] = []
  let from = 0
  text.split(/^[ \t]*```/m).forEach((piece, i) => {
    if (i % 2) {
      const [language = '', ...lines] = piece.split('\n')
      found.push({ kind: 'code', language: language.trim(), text: lines.join('\n').trimEnd() })
      return
    }
    for (const line of piece.split('\n')) {
      if (/^[\s|:-]*$/.test(line)) continue
      const words = plainWords(line)
      if (!words.length) continue
      found.push({ kind: 'words', from, words, heading: /^\s*#/.test(line), bullet: /^\s*(?:[-*+]|\d+\.)\s/.test(line) })
      from += words.length
    }
  })
  return found
}

export const wordsOf = (all: Part[]) => all.flatMap((part) => (part.kind === 'words' ? part.words : []))

const bare = (word: string) => word.toLowerCase().replace(/[^\p{L}\p{N}]/gu, '')

/** Where a sentence that is being said begins in the whole answer, looking on from the last one. */
export function begins(all: string[], sentence: string[], after = 0): number {
  const wanted = sentence.map(bare).filter(Boolean).slice(0, 4)
  if (!wanted.length) return -1
  const plain = all.map(bare)
  const fits = (at: number) => wanted.every((word, i) => plain[at + i] === word)
  for (let at = after; at < plain.length; at++) if (fits(at)) return at
  for (let at = 0; at < after; at++) if (fits(at)) return at
  return -1
}

/** The first sentence, for the big line. */
export function headline(text: string): string {
  const all = parts(text).filter((part) => part.kind === 'words')
  const first = all.find((part) => !part.heading) ?? all[0]
  if (!first) return ''
  const line = first.words.join(' ')
  const sentence = /^.{12,}?[.!?](?=\s|$)/.exec(line)?.[0] ?? line
  return sentence.length > 130 ? `${sentence.slice(0, 129).trimEnd()}…` : sentence
}
