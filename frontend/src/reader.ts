const LONGEST = 900 // characters read aloud from one reply
const SHORT = 25
// The end of a sentence, with the marks that close it.
const END = /[.!?…]+["'”’)\]*_]*(?=\s)|\n/g
// "Dr." and "e.g." do not end one.
const GOES_ON = /(?:^|[\s(])(?:(?:[A-Za-z]\.)+|(?:Dr|Mr|Mrs|Ms|Prof|St|No|vs|approx|etc)\.)$/

/** Cuts a reply into sentences while it is being written, and leaves out what cannot be heard. */
export class Reader {
  private rest = ''
  private inCode = false
  private read = 0

  constructor(private readonly say: (sentence: string) => void) {}

  add(text: string): void {
    this.rest += text
    for (;;) {
      const end = this.nextEnd()
      if (end < 0) return
      this.take(this.rest.slice(0, end))
      this.rest = this.rest.slice(end)
    }
  }

  /** Leaves out what was not read yet. */
  drop(): void {
    this.rest = ''
    this.inCode = false
  }

  end(): void {
    this.take(this.rest)
    this.rest = ''
  }

  private nextEnd(): number {
    const line = this.rest.indexOf('\n')
    if (this.inCode || /^\s*(```|\|)/.test(this.rest)) return line + 1 || -1
    for (const match of this.rest.matchAll(END)) {
      const end = match.index + match[0].length
      if (match[0] === '\n') return end
      // A list number such as "1." is not a sentence, and very short ones sound chopped.
      if (end >= SHORT && !GOES_ON.test(this.rest.slice(0, end))) return end
    }
    return -1
  }

  private take(piece: string): void {
    if (piece.trimStart().startsWith('```')) {
      const complete = !this.inCode && /```.*```\s*$/.test(piece)
      this.inCode = !this.inCode
      if (this.inCode) this.speak('There is code on the screen.')
      if (complete) this.inCode = false
      return
    }
    if (this.inCode || piece.trimStart().startsWith('|')) return
    if (/\w/.test(piece)) this.speak(piece.trim())
  }

  private speak(sentence: string): void {
    if (this.read > LONGEST) return
    this.read += sentence.length
    this.say(this.read > LONGEST ? `${sentence} The rest is on the screen.` : sentence)
  }
}
