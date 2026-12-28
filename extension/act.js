// Runs inside a page, in a world that the page's own scripts cannot reach. It is sent there as text,
// so it has to contain everything it uses.

/** Looks at one numbered control, or uses it. Looking returns what the user has to know, and a
 *  `key` made from it. Using it needs the same key: check and step happen without a pause, so the
 *  page cannot change in between. `change` is null, {click: true} or {value, keep, enter}. */
export function step(number, sites, expected, change, mode) {
  const host = (address) => new URL(address).host.replace(/^www\./, '')
  const origin = self === top && self.origin === 'null' ? location.origin : self.origin
  if (!/^https?:/.test(origin) || !sites.includes(host(origin))) return { gone: true }
  const node = globalThis.__pai?.nodes.get(number)
  if (!node?.isConnected) return { gone: true }

  const SECRET = /pass(word|code|wd)|one.?time|\botp\b|\bpin\b|cvv|cvc|card.?(number|no)|security.?code/i
  const tidy = (text, limit) => {
    const flat = (text ?? '').replace(/\s+/g, ' ').trim()
    return flat.length > limit ? `${flat.slice(0, limit)}…` : flat
  }
  const parent = (element) => element.parentElement ?? element.getRootNode().host ?? null
  const closest = (element, selector) => {
    for (let each = element; each; each = parent(each)) if (each.matches(selector)) return each
    return null
  }
  const shown = (element) => {
    const box = element.getBoundingClientRect()
    return (
      box.width > 1 &&
      box.height > 1 &&
      element.checkVisibility({ opacityProperty: true, visibilityProperty: true })
    )
  }
  /** What a button without words shows. */
  const iconOf = (element) => {
    const icon = element.querySelector('[aria-label],img[alt],svg > title')
    return icon?.getAttribute('aria-label') || icon?.getAttribute('alt') || icon?.textContent || ''
  }
  const nameOf = (element) => {
    const by = element.getAttribute('aria-labelledby')?.split(/\s+/) ?? []
    const texts = by.map((id) => element.getRootNode().getElementById?.(id)?.textContent ?? '')
    return tidy(
      texts.join(' ').trim() ||
        element.ariaLabel ||
        [...(element.labels ?? [])].map((label) => label.innerText).join(' ') ||
        element.placeholder ||
        element.title ||
        element.name ||
        iconOf(element),
      100,
    )
  }
  /** Everything below an element, also inside its parts with a tree of their own. */
  const below = (root) => {
    const found = []
    const visit = (element) => {
      if (found.length > 20_000) return
      found.push(element)
      // Only for HTML: it throws for a drawing, and pages are full of drawn icons.
      const shadow = element instanceof HTMLElement ? chrome.dom.openOrClosedShadowRoot(element) : null
      for (const child of [...(shadow?.children ?? []), ...element.children]) visit(child)
    }
    visit(root)
    return found
  }
  const isEditor = (element) =>
    element.tagName === 'TEXTAREA' || (element.isContentEditable && !parent(element)?.isContentEditable)
  const isField = (element) =>
    ['INPUT', 'SELECT', 'TEXTAREA'].includes(element.tagName) || isEditor(element)
  const kindOf = (element) => {
    if (element.tagName === 'SELECT') return 'list'
    if (element.tagName === 'INPUT') {
      if (['checkbox', 'radio', 'file'].includes(element.type)) return element.type
      if (['submit', 'button', 'reset', 'image'].includes(element.type)) return 'button'
      return 'field'
    }
    if (isEditor(element)) return 'editor'
    if (element.tagName === 'A' && element.href) return 'link'
    return element.role || 'button'
  }
  const isSecret = (element) => {
    const about = `${nameOf(element)} ${element.name} ${element.id} ${element.autocomplete}`
    return (
      element.type === 'password' ||
      SECRET.test(about) ||
      /\bcc-|one-time/.test(element.autocomplete ?? '') ||
      Boolean(globalThis.__pai.secrets?.has(element)) // it was one before the page made it visible
    )
  }
  const valueOf = (element) => {
    const kind = kindOf(element)
    if (kind === 'checkbox' || kind === 'radio') return element.checked ? 'on' : 'off'
    if (kind === 'list') return [...element.selectedOptions].map((option) => option.text).join(', ')
    return kind === 'editor' && element.tagName !== 'TEXTAREA' ? element.innerText : element.value
  }

  const kind = kindOf(node)
  const form = node.form ?? closest(node, 'form')
  const texts = form
    ? [...form.elements].filter((each) => ['field', 'editor'].includes(kindOf(each)) && shown(each))
    : []
  const action = form ? new URL(form.getAttribute('action') || location.href, document.baseURI) : null
  const search =
    (node.type === 'search' ||
      node.role === 'searchbox' ||
      Boolean(closest(node, 'search,[role=search]')) ||
      (form?.method === 'get' &&
        texts.length === 1 &&
        /^(q|query|search|search_query|s|k|p)$/i.test(texts[0].name))) &&
    (!action || (/^https?:$/.test(action.protocol) && host(action.href) === host(location.href)))
  const label =
    kind === 'button' && node.tagName === 'INPUT'
      ? tidy(node.value, 200) || nameOf(node)
      : isField(node)
        ? nameOf(node)
        : tidy(node.innerText, 200) || nameOf(node)
  const about = {
    kind,
    label,
    hidden: isField(node) && kind !== 'button' ? '' : tidy(node.ariaLabel || node.title, 200),
    href: kind === 'link' && /^https?:$/.test(node.protocol) ? node.href : '',
    download: node.hasAttribute('download'),
    disabled: Boolean(node.disabled) || node.ariaDisabled === 'true',
    readonly: Boolean(node.readOnly) || node.ariaReadOnly === 'true',
    secret: isField(node) && isSecret(node),
    submits: Boolean(form) && ['submit', 'image'].includes(node.type),
    target: action && /^https?:$/.test(action.protocol) ? host(action.href) : '',
    search,
    url: location.href,
    title: document.title,
  }
  if (isField(node) && !about.secret && kind !== 'button') about.value = valueOf(node)
  // A button without any name: the reading of the page left behind how to guess what it is.
  if (!isField(node) && !about.label && !about.hidden) about.guess = globalThis.__pai.guess?.(node) ?? null

  if (mode === 'click') {
    // What a click may send or change: the nearest dialog or form, otherwise the main part.
    const area =
      closest(node, 'dialog,[role=dialog],[role=alertdialog],form,[role=form]') ??
      form ??
      closest(node, 'main,[role=main],article')
    const inside = area ? below(area) : []
    const mail = /[\w.+-]+@[\w-]+(?:\.[\w-]+)+/g
    const people = new Set()
    for (const each of inside) {
      for (const name of ['email', 'data-hovercard-id', 'title', 'aria-label', 'data-tooltip']) {
        for (const found of (each.getAttribute(name) ?? '').match(mail) ?? []) people.add(found)
      }
      if (each.children.length === 0 && !isField(each) && !each.isContentEditable) {
        for (const found of (each.textContent ?? '').match(mail) ?? []) people.add(found)
      }
    }
    const fields = inside.filter(
      (each) => isField(each) && each !== node && kindOf(each) !== 'button' && each.type !== 'hidden',
    )
    about.fields = fields.slice(0, 60).flatMap((each) => {
      const value = isSecret(each) ? (each.value ? 'filled in' : '') : tidy(valueOf(each), 3000)
      if (!value || (value === 'off' && each.type === 'radio')) return []
      for (const found of value.match(mail) ?? []) people.add(found)
      return [{ name: nameOf(each), value, shown: shown(each) }]
    })
    about.more = Math.max(0, fields.length - 60)
    about.people = [...people].slice(0, 30)
    about.chosen = inside
      .filter((each) => each !== area && each.matches('[aria-selected=true],[aria-checked=true]'))
      .slice(0, 20)
      .map((each) => tidy((closest(each, 'tr,li,[role=row]') ?? each).innerText, 120))
    about.total = tidy(area?.innerText.match(/\btotal\b[^\d\n]{0,40}\d[\d.,]*[^\n]{0,8}/i)?.[0], 60)
    // A payment, also if the button only says "Continue".
    about.card = fields.some(
      (each) => /^cc-/.test(each.autocomplete ?? '') || /card.?(number|no)\b/i.test(`${nameOf(each)} ${each.name} ${each.id}`),
    )
    // What a dialog asks, without the words on its buttons.
    const dialog = closest(node, 'dialog,[role=dialog],[role=alertdialog]')
    let asks = dialog?.innerText ?? ''
    for (const each of dialog ? below(dialog) : []) {
      if (each.matches('button,[role=button],a') && each.innerText) asks = asks.replace(each.innerText, ' ')
    }
    about.asks = tidy(asks, 1500)
    about.writing = below(document.body).some(
      (each) => isEditor(each) && shown(each) && valueOf(each).trim() !== '',
    )
  }
  // Counters such as "(3)" in a title change by themselves.
  const key = JSON.stringify({ ...about, title: about.title.replace(/\d+/g, '#') })
  if (!change) return { about, key }
  if (key !== expected) return { changed: true }

  node.scrollIntoView({ block: 'center', behavior: 'instant' })
  if (change.click) {
    const box = node.getBoundingClientRect()
    const at = { clientX: box.x + box.width / 2, clientY: box.y + box.height / 2 }
    const common = { bubbles: true, cancelable: true, composed: true, view: window, ...at }
    const pointer = { ...common, pointerId: 1, pointerType: 'mouse', isPrimary: true }
    node.dispatchEvent(new PointerEvent('pointerover', pointer))
    node.dispatchEvent(new MouseEvent('mouseover', common))
    node.dispatchEvent(new PointerEvent('pointerdown', { ...pointer, buttons: 1 }))
    node.dispatchEvent(new MouseEvent('mousedown', { ...common, buttons: 1, detail: 1 }))
    node.focus?.({ preventScroll: true })
    node.dispatchEvent(new PointerEvent('pointerup', pointer))
    node.dispatchEvent(new MouseEvent('mouseup', { ...common, detail: 1 }))
    node.click()
    return { done: true }
  }

  const told = (type, text) => {
    const init = { bubbles: true, composed: true }
    node.dispatchEvent(
      type === 'input'
        ? new InputEvent('input', { ...init, inputType: 'insertText', data: text })
        : new Event(type, init),
    )
  }
  if (kind === 'checkbox' || kind === 'radio') {
    if (node.checked !== (change.value === 'on')) node.click()
  } else if (kind === 'list') {
    const options = [...node.options].filter((option) => !option.disabled)
    const wanted = change.value.trim().toLowerCase()
    const same = options.filter((o) => [o.text, o.value].some((t) => t.trim().toLowerCase() === wanted))
    const like = options.filter((o) => o.text.toLowerCase().includes(wanted))
    const option = same[0] ?? (like.length === 1 ? like[0] : null)
    if (!option) return { options: options.slice(0, 60).map((o) => tidy(o.text, 60)) }
    option.selected = true
    told('input')
    told('change')
  } else if (kind === 'editor' && node.tagName !== 'TEXTAREA') {
    node.focus()
    const selection = node.ownerDocument.getSelection()
    selection.selectAllChildren(node)
    if (change.keep) selection.collapseToStart()
    document.execCommand('insertText', false, change.value)
  } else {
    const type = node.tagName === 'TEXTAREA' ? HTMLTextAreaElement : HTMLInputElement
    const text = change.keep ? node.value + change.value : change.value
    node.focus()
    Object.getOwnPropertyDescriptor(type.prototype, 'value').set.call(node, text)
    told('input', change.value)
    told('change')
  }
  if (change.enter) {
    // Never send a box that did not take the text.
    const flat = (text) => text.replace(/\s+/g, ' ').trim()
    if (kind === 'editor' && !flat(valueOf(node)).includes(flat(change.value))) {
      return { done: true, value: valueOf(node), ignored: true }
    }
    const init = { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true, composed: true }
    const goesOn = node.dispatchEvent(new KeyboardEvent('keydown', init))
    node.dispatchEvent(new KeyboardEvent('keypress', init))
    node.dispatchEvent(new KeyboardEvent('keyup', init))
    if (goesOn && kind === 'editor') return { done: true, value: valueOf(node), ignored: true }
    if (goesOn) form?.requestSubmit()
  }
  return { done: true, value: valueOf(node) }
}
