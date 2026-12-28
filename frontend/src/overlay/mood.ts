export type Mood = 'laugh' | 'love' | 'wow' | 'playful'

/** Looked at in this order. The words are hers, so they are few and clear. */
const SIGNS: [Mood, RegExp][] = [
  ['laugh', /\b(?:(?:ha|he){2,}h?|lol|hilarious|(?:that's|that is|very|so) funny|cracks? me up|makes? me laugh)\b|[😂🤣😆😄😁]/iu],
  ['love', /\b(?:love (?:you|it|that|this)|adore|sweetheart|miss(?:ed)? you|that's sweet|how sweet)\b|[❤😍🥰😘💜💕]/iu],
  ['wow', /\b(?:wow|whoa|incredible|impressive|i'm impressed|amazing)\b|[🤩😮😲]/iu],
  ['playful', /\b(?:teas(?:e|ing)|naughty|cheeky|mischie\w+|flirt\w*|darling|handsome|gorgeous|trouble(?:maker)?|don't tempt me|behave|dare you)\b|[😉😏😜😈]/iu],
]

/** What her face shows while she says this. Null is her usual face. */
export function moodOf(text: string): Mood | null {
  const said = text.replaceAll('’', "'")
  return SIGNS.find(([, sign]) => sign.test(said))?.[0] ?? null
}
