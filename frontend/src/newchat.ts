const KIND = '(?:chat|conversation|prompt|session|thread)'
const ASKING = "(?:(?:hey|hi|okay|ok)[, ]+)?(?:(?:luna|deskvela)[, ]+)?(?:(?:can|could|would|will) you |let's |i want to |i'd like to )?(?:please )?(?:just )?"
const VERB = '(?:(?:open|start|begin|create|make|give me|go to|switch to)(?: up)?(?: me)? )?'
const NEW = `(?:an? |the )?(?:(?:brand )?new|fresh|another(?: new)?|blank|empty) ${KIND}`
const WISH = new RegExp(`^${ASKING}${VERB}${NEW}(?:,? (?:for me|please|now|window|here|(?:in|with|for|on) (?:this |the )?(?:luna|deskvela|personal ai|you|yourself|this app)))*(?:[.!?]*$|(?:[.,]? (?:and then|and|then) |[.:!] )(.+)$)`, 'is')

/** What to say first in a new conversation if this asks for one; empty if there is nothing else, and
 *  null if it asks for something different, such as a new chat in another program. */
export function newChat(text: string): string | null {
  const found = WISH.exec(text.trim())
  return found && (found[1] ?? '').trim()
}
