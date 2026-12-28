// Runs inside a page, in a world that the page's own scripts cannot reach. It is sent there as text,
// so it has to contain everything it uses.

/** Finds the field for a one-time code and, with a `value`, types it there. It never tells what is
 *  in a field, never sends a form, and leaves everything about a payment alone. */
export function enterCode(value, sites) {
  const host = (address) => new URL(address).host.replace(/^www\./, '')
  const origin = self === top && self.origin === 'null' ? location.origin : self.origin
  if (!/^https?:/.test(origin) || !sites.includes(host(origin))) return null

  const CODE = /\botp|one.?time|verif|pass.?code|\b2fa\b|\bmfa\b|(^|[^a-z])(code|pin)([^a-z]|$)|(security|login|access|confirm(ation)?|auth(entication)?|sms|e?mail).?code/i
  const OTHER = /promo|coupon|discount|voucher|gift|referr|invit|zip|post.?(al|code)|country|area.?code|cvv|cvc|card|captcha|search|qr/i
  const MONEY = /(₹|\brs\.?|\binr|\busd|\beur|[$€£])\s?\d|\d\s?(₹|€|£|\$|inr\b|usd\b|eur\b)/i
  const PAYING = /\b(pay|payment|payable|transaction|merchant|purchase|debit|transfer|beneficiary)\b/i

  const all = []
  const visit = (element) => {
    if (all.length > 20_000) return
    all.push(element)
    const shadow = element instanceof HTMLElement ? chrome.dom.openOrClosedShadowRoot(element) : null
    for (const child of [...(shadow?.children ?? []), ...element.children]) visit(child)
  }
  visit(document.documentElement)
  const fields = all.filter((each) => {
    if (each.tagName !== 'INPUT' || each.disabled || each.readOnly) return false
    if (!['text', 'tel', 'number', 'password'].includes(each.type)) return false
    const box = each.getBoundingClientRect()
    return box.width > 1 && box.height > 1 && each.checkVisibility({ opacityProperty: true, visibilityProperty: true })
  })
  const named = (each) =>
    [each.name, each.id, each.placeholder, each.ariaLabel, each.autocomplete, each.title,
      ...[...(each.labels ?? [])].map((label) => label.innerText)].join(' ').replace(/([a-z])([A-Z])/g, '$1 $2')
  const forCode = (each) => /one-time-code/.test(each.autocomplete)
  if (fields.some((each) => /\bcc-/.test(each.autocomplete) || /card.?(number|no)\b|cvv|cvc/i.test(named(each)))) {
    return { payment: true }
  }

  // Many pages have one small box for each character.
  const small = fields.filter((each) => each.maxLength === 1 || each.getBoundingClientRect().width <= 70)
  let chosen = []
  if (small.length >= 4 && small.length <= 8 && small.length === fields.filter((each) => each.type !== 'password' || small.includes(each)).length) {
    chosen = small
  } else {
    const fits = fields.filter(
      (each) => forCode(each) || (CODE.test(named(each)) && !OTHER.test(named(each)) && (each.type !== 'password' || /\botp|one.?time|code/i.test(named(each)))),
    )
    const sure = fits.filter(forCode)
    const best = sure.length ? sure : fits
    if (best.length > 1) return { unclear: true }
    chosen = best
  }
  if (!chosen.length) return { none: true }

  // A bank asks for such a code to confirm a payment.
  let area = chosen[0].form
  for (let each = chosen[0].parentElement; !area && each; each = each.parentElement) {
    if (each.matches('dialog,[role=dialog],main')) area = each
  }
  const about = (area ?? document.body).innerText.slice(0, 5000)
  if (MONEY.test(about) && PAYING.test(about)) return { payment: true }
  if (value === null) return { found: true, boxes: chosen.length }
  if (chosen.length > 1 && chosen.length !== value.length) return { boxes: chosen.length, wrong: true }

  // Whoever reads the page later is not told what is in these fields.
  const memory = (globalThis.__pai ??= { nodes: new Map(), known: new WeakMap(), secrets: new WeakSet() })
  for (const each of chosen) memory.secrets.add(each)
  const set = (each, text) => {
    each.focus()
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(each, text)
    const init = { bubbles: true, composed: true }
    each.dispatchEvent(new InputEvent('input', { ...init, inputType: 'insertText', data: text }))
    each.dispatchEvent(new Event('change', init))
  }
  chosen[0].scrollIntoView({ block: 'center', behavior: 'instant' })
  if (chosen.length === 1) set(chosen[0], value)
  else chosen.forEach((each, i) => set(each, value[i]))
  return { done: true, kept: chosen.map((each) => each.value).join('') === value }
}
