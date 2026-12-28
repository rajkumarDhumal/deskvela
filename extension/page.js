// These functions run inside a page, in a world that the page's own scripts cannot reach. They are
// sent there as text, so each has to contain everything it uses.

export function originOf() {
  const box = document.documentElement.getBoundingClientRect()
  // Some servers isolate a page from its own site. The address of the tab was checked already.
  const origin = self === top && self.origin === 'null' ? location.origin : self.origin
  return { origin, shown: innerWidth > 20 && innerHeight > 20 && box.width > 20 }
}

/** The page as lines of text. Links and controls get numbers, counted from `first`. A control that
 *  still has the same text keeps its number. `patience` is how long to wait for a quiet page. */
export async function outline(first, sites, patience) {
  const MAX_CHARS = 300_000
  const host = (address) => new URL(address).host.replace(/^www\./, '')
  const origin = self === top && self.origin === 'null' ? location.origin : self.origin
  if (!/^https?:/.test(origin) || !sites.includes(host(origin))) return null

  // Many pages fill themselves in after loading. Wait until nothing is added for a moment.
  await new Promise((done) => {
    let quiet = setTimeout(finish, 400)
    const limit = setTimeout(finish, patience)
    const watch = new MutationObserver(() => {
      clearTimeout(quiet)
      quiet = setTimeout(finish, 400)
    })
    function finish() {
      watch.disconnect()
      clearTimeout(quiet)
      clearTimeout(limit)
      done()
    }
    watch.observe(document, { childList: true, subtree: true })
  })
  // Nothing moves in a tab in the background, so what fades in would stay invisible.
  for (const animation of document.getAnimations()) {
    try {
      animation.finish()
    } catch {
      // it never ends
    }
  }

  const memory = (globalThis.__pai ??= {
    nodes: new Map(), // number -> element
    known: new WeakMap(), // element -> its number and text
    secrets: new WeakSet(), // password fields, also after the page made them visible
  })
  const SKIPPED = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'SVG', 'CANVAS', 'OBJECT', 'IFRAME'])
  const SECRET = /pass(word|code|wd)|one.?time|\botp\b|\bpin\b|cvv|cvc|card.?(number|no)|security.?code/i
  const ROLES = new Set(['button', 'link', 'tab', 'menuitem', 'menuitemcheckbox', 'menuitemradio', 'option',
    'checkbox', 'radio', 'switch', 'treeitem'])
  const items = {}
  const main = []
  const menus = []
  let lines = main
  let line = ''
  let start = ''
  let next = first
  let chars = 0
  let row = false
  const flush = () => {
    const text = line.replace(/\s+/g, ' ').trim()
    if (text && chars < MAX_CHARS) {
      lines.push(start + text)
      chars += text.length
    }
    line = ''
    if (text) start = ''
  }
  const tidy = (text, limit) => {
    const flat = (text ?? '').replace(/\s+/g, ' ').trim()
    return flat.length > limit ? `${flat.slice(0, limit)}…` : flat
  }
  const parent = (element) => element.assignedSlot ?? element.parentElement ?? element.getRootNode().host ?? null
  const fades = (element) => {
    for (let each = element; each; each = parent(each)) {
      const style = getComputedStyle(each)
      if (style.opacity !== '0') continue
      if (!/[1-9]/.test(style.transitionDuration) && style.animationName === 'none') return false
    }
    return true
  }
  const seen = new Map()
  const shown = (element) => {
    if (!element) return true
    if (!seen.has(element)) {
      const style = getComputedStyle(element)
      let visible
      if (style.display === 'contents') { // has no box of its own
        visible = style.visibility === 'visible' && shown(parent(element))
      } else {
        const box = element.getBoundingClientRect()
        visible =
          (box.width > 1 || box.height > 1) &&
          element.checkVisibility({ visibilityProperty: true }) &&
          // Text that appears when the user scrolls to it belongs to the page.
          (element.checkVisibility({ opacityProperty: true }) || fades(element))
      }
      seen.set(element, visible)
    }
    return seen.get(element)
  }
  const children = (element) => {
    const shadow = element instanceof HTMLElement ? chrome.dom.openOrClosedShadowRoot(element) : null
    if (shadow) return shadow.childNodes
    const slotted = element.tagName === 'SLOT' ? element.assignedNodes() : []
    return slotted.length ? slotted : element.childNodes
  }
  /** Like innerText, but also finds the text of web components. */
  const textOf = (element, limit) => {
    const own = tidy(element.innerText, limit)
    if (own) return own
    let text = ''
    const collect = (node) => {
      if (text.length > limit) return
      if (node.nodeType === Node.TEXT_NODE) text += shown(node.parentElement) ? node.data : ''
      else if (node.nodeType === Node.ELEMENT_NODE && !SKIPPED.has(node.tagName.toUpperCase())) {
        for (const child of children(node)) collect(child)
        text += ' '
      }
    }
    collect(element)
    return tidy(text, limit)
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
  // What the parts of an icon are usually called. The first one that fits counts.
  const ICONS = [
    ['Send', /\b(send|submit|paper ?plane)\b/], ['Stop', /\b(stop|halt|abort)\b/], ['Delete', /\b(trash\w*|delete|remove|bin)\b/],
    ['Attach', /\b(attach\w*|paper ?clip|upload)\b/], ['Microphone', /\b(mic|microphone|dictat\w*|voice)\b/],
    ['Close', /\b(close|dismiss|cross|xmark|x)\b/], ['Settings', /\b(settings?|gear|cog)\b/], ['Search', /\b(search|magnif\w*)\b/],
    ['Edit', /\b(edit|pencil|pen)\b/], ['Copy', /\b(copy|clipboard)\b/], ['Share', /\bshare\b/], ['Download', /\bdownload\b/],
    ['Pause', /\bpause\b/], ['Play', /\bplay\b/], ['Reload', /\b(refresh|reload|retry|regenerate|rotate)\b/],
    ['More', /\b(ellipsis|dots|kebab|more|menu|hamburger|bars)\b/], ['Add', /\b(plus|add)\b/],
    ['Back', /\b(back|(arrow|chevron) left)\b/], ['Next', /\b(next|(arrow|chevron) right)\b/],
    ['Arrow up', /\b(arrow|chevron) up\b/], ['Arrow down', /\b((arrow|chevron) down|caret)\b/],
    ['Full screen', /\b(expand|maximi[sz]e|full ?screen)\b/],
  ]
  /** Whether a drawing is one filled square, which means "stop" beside a text box. */
  const isSquare = (drawing) => {
    const parts = [...drawing.querySelectorAll('rect,path,circle,line,polyline,polygon,ellipse')].filter((each) => {
      const box = each.getBBox()
      return box.width > 0 && box.height > 0 && getComputedStyle(each).fill !== 'none'
    })
    if (parts.length !== 1 || !parts[0].isPointInFill) return false
    const box = parts[0].getBBox()
    if (Math.abs(box.width - box.height) > 0.15 * box.width) return false
    return [[0.12, 0.12], [0.88, 0.12], [0.5, 0.5], [0.12, 0.88], [0.88, 0.88]].every(([x, y]) =>
      parts[0].isPointInFill(new DOMPoint(box.x + x * box.width, box.y + y * box.height)))
  }
  /** What a button without any name is, from its picture and its place: a word such as Send, or
   *  nothing, and where it is. Kept for the step, because the picture can change in between. */
  const guess = (element) => {
    const drawing = element.querySelector('svg')
    const picture = drawing ?? element.querySelector('img')
    const told = []
    for (const each of [element, picture, ...(drawing?.querySelectorAll('use,[id],[data-icon]') ?? [])]) {
      if (!each) continue
      for (const name of ['data-testid', 'data-icon', 'data-action', 'data-tooltip', 'id', 'href', 'xlink:href']) told.push(each.getAttribute(name) ?? '')
      // Classes mostly say how something looks. These few name a picture.
      for (const name of each.classList) if (/^(lucide|icon|fa|bi|ti|i|ph|mdi)-|[-_]?icon$/i.test(name)) told.push(name)
    }
    if (picture?.tagName === 'IMG') told.push(picture.src.startsWith('data:') ? '' : (picture.src.split(/[?#]/)[0].split('/').pop() ?? ''))
    for (const id of element.getAttribute('aria-describedby')?.split(/\s+/) ?? []) {
      told.push(element.getRootNode().getElementById?.(id)?.textContent ?? '')
    }
    const words = told.join(' ').replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[^A-Za-z]+/g, ' ').toLowerCase()
    let word = ICONS.find(([, fits]) => fits.test(words))?.[0] ?? ''
    const own = element.getBoundingClientRect()
    let place = ''
    let around = parent(element)
    for (let i = 0; around && i < 8 && !place; i++, around = parent(around)) {
      const box = [...around.querySelectorAll('textarea,[contenteditable=true],[contenteditable=""],[contenteditable=plaintext-only]')].find(shown)
      if (box) {
        if (around.getBoundingClientRect().height > Math.max(420, innerHeight * 0.6)) break // the whole page
        place = `beside the text box${nameOf(box) ? ` “${tidy(nameOf(box), 40)}”` : ''}`
        // The last one at the lower right sends what is written, or stops the answer.
        const last = [...around.querySelectorAll('button,[role=button]')].filter(shown).every((each) => {
          const other = each.getBoundingClientRect()
          return each === element || element.contains(each) || other.bottom < own.top || other.left < own.right - 2
        })
        const at = box.getBoundingClientRect()
        if (last && own.right > at.left + at.width / 2 && ['', 'Arrow up', 'Next'].includes(word)) {
          word = drawing && isSquare(drawing) ? 'Stop' : 'Send'
        }
      } else {
        const text = textOf(around, 60)
        if (text) place = `next to “${text}”`
      }
    }
    if (!place) {
      const across = own.x + own.width / 2 < innerWidth / 3 ? 'left' : own.x + own.width / 2 > (innerWidth * 2) / 3 ? 'right' : 'middle'
      place = `${own.y + own.height / 2 < innerHeight / 2 ? 'upper' : 'lower'} ${across} of the page`
    }
    return { word, place }
  }
  memory.guess = guess
  const UNNAMED = new Set(['button', 'link', 'menuitem', 'switch', 'tab'])
  let unnamed = 0
  /** The text for a button that has none. Pages have many small ones, so only so many are told. */
  const guessed = (element, kind) => {
    const box = element.getBoundingClientRect()
    if (!UNNAMED.has(kind) || box.width < 12 || box.height < 12 || box.width > 120 || box.height > 120) return ''
    if (!element.querySelector('svg,img,i,span,canvas') || unnamed >= 40) return ''
    unnamed++
    const { word, place } = guess(element)
    return `${word ? `${word}? ` : ''}(icon without a name, ${place})`
  }
  const numbered = (element, kind, label, more = {}) => {
    const same = `${kind} ${label} ${more.url ?? ''}`
    let known = memory.known.get(element)
    if (known?.same !== same) {
      known = { number: next++, same }
      memory.known.set(element, known)
      memory.nodes.set(known.number, element)
    }
    items[known.number] = { kind, label, hidden: '', url: '', download: false, ...more }
    return known.number
  }

  const link = (element) => {
    const label =
      textOf(element, 200) ||
      tidy(element.ariaLabel || element.title, 200) ||
      tidy([...element.querySelectorAll('img')].map((image) => image.alt).join(' '), 200)
    if (!label) return ''
    if (!/^https?:$/.test(element.protocol)) return `[${numbered(element, 'button', label)} button: ${label}]`
    const number = numbered(element, 'link', label, {
      url: element.href,
      hidden: tidy(element.ariaLabel, 200),
      download: element.hasAttribute('download'),
    })
    const other = host(element.href)
    return `[${number}: ${label}${other === host(location.href) ? '' : ` → ${other}`}]`
  }
  const button = (element, kind, label) => {
    label ||= guessed(element, kind)
    if (!label) return ''
    if (element.disabled || element.ariaDisabled === 'true') return `(${kind}, disabled: ${label})`
    const state = element.ariaChecked ?? element.ariaSelected ?? element.ariaExpanded
    const told = { true: ', on', false: ', off' }[element.ariaExpanded === state ? '' : state] ?? ''
    return `[${numbered(element, kind, label)} ${kind}: ${label}${told}]`
  }
  const field = (element) => {
    const kind = element.tagName === 'SELECT' ? 'list' : element.tagName === 'INPUT' ? element.type : 'editor'
    if (kind === 'hidden') return ''
    if (['submit', 'button', 'reset', 'image'].includes(kind)) {
      return button(element, 'button', tidy(element.value, 100) || nameOf(element) || kind)
    }
    const name = nameOf(element)
    if (kind === 'file') return `(file: ${name}, only for the user)`
    const about = `${name} ${element.name} ${element.id} ${element.autocomplete}`
    if (kind === 'password') memory.secrets.add(element)
    if (memory.secrets.has(element) || SECRET.test(about) || /\bcc-|one-time/.test(element.autocomplete ?? '')) {
      return `(field: ${name}, only for the user)`
    }
    if (kind === 'checkbox' || kind === 'radio') {
      return `[${numbered(element, kind, name)} ${kind}: ${name}, ${element.checked ? 'on' : 'off'}]`
    }
    const value =
      kind === 'list'
        ? [...element.selectedOptions].map((option) => option.text).join(', ')
        : 'value' in element ? element.value : element.innerText
    const shape = kind === 'list' || kind === 'editor' ? kind : 'field'
    const now = value.trim() ? `, contains “${tidy(value, shape === 'editor' ? 20_000 : 500)}”` : ''
    return `[${numbered(element, shape, name)} ${shape}: ${name}${now}]`
  }

  /** Tables that hold data, not ones that only arrange the page. */
  const isDataRow = (element) =>
    element.children.length > 1 && !element.querySelector('table,ul,ol,h1,h2,h3') && element.innerText.length < 1500

  const walk = (node) => {
    if (chars >= MAX_CHARS) return
    if (node.nodeType === Node.TEXT_NODE) {
      if (node.data.trim() === '') line += ' '
      else if (shown(node.parentElement)) line += node.data
      return
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return
    const tag = node.tagName.toUpperCase()
    if (SKIPPED.has(tag)) return
    const { display, cursor } = getComputedStyle(node)
    if (display === 'none') return
    if (tag === 'BR') {
      if (row) line += ' '
      else flush()
      return
    }
    if (tag === 'A' && node.href) {
      const text = shown(node) ? link(node) : ''
      if (text) {
        line += ` ${text} `
        return
      }
    }
    if (['INPUT', 'SELECT', 'TEXTAREA'].includes(tag) || node.isContentEditable) {
      if (shown(node)) line += ` ${field(node)} `
      return
    }
    const role = tag === 'BUTTON' ? 'button' : (node.role ?? '')
    if (ROLES.has(role) && shown(node)) {
      const text = button(node, role === 'link' ? 'button' : role, textOf(node, 200) || nameOf(node))
      if (text) {
        line += ` ${text} `
        return
      }
    }
    if (tag === 'IMG') {
      const alt = tidy(node.alt, 200)
      if (shown(node) && alt.length > 2) line += ` (picture: ${alt}) `
      return
    }
    if (tag === 'PRE' && shown(node)) {
      flush()
      for (const text of node.innerText.split('\n')) {
        if (text.trim() && chars < MAX_CHARS) {
          lines.push(text.trimEnd())
          chars += text.length
        }
      }
      return
    }
    const cell = display === 'table-cell'
    const block = !cell && !/^(inline|contents|ruby)/.test(display)
    const outer = row
    if (block && !row) flush()
    else if (block) line += ' '
    if (/^H[1-6]$/.test(tag)) start = `${'#'.repeat(Number(tag[1]))} `
    else if (tag === 'LI') start = '- '
    if (tag === 'TR' || role === 'row') row = row || isDataRow(node)
    // Lists of mails or files react to a click on the whole entry.
    if (cursor === 'pointer' && shown(node) && getComputedStyle(parent(node) ?? node).cursor !== 'pointer') {
      const text = textOf(node, 200)
      if (text) line += ` [${numbered(node, 'item', text)} item] `
      else if (!node.querySelector('button,a,input,[role=button]') && !nameOf(node)) {
        const label = guessed(node, 'button')
        if (label) line += ` [${numbered(node, 'button', label)} button: ${label}] `
      }
    }
    if (tag === 'SUP' && !node.querySelector('a')) line += '^'
    if (tag === 'SUB') line += '_'
    // Menus come last, so that a long one does not push the page itself out of the result.
    const menu =
      lines === main &&
      (tag === 'NAV' || role === 'navigation' ||
        (tag === 'FOOTER' && !node.parentElement?.closest('article,section,li,blockquote,main')))
    if (menu) lines = menus
    for (const child of children(node)) walk(child)
    if (cell) line += ' | '
    row = outer
    if (block && !row) flush()
    else if (block) line += ' '
    if (menu) lines = main
    if (/^(H[1-6]|LI)$/.test(tag)) start = ''
  }
  walk(document.body ?? document.documentElement)
  flush()
  return { lines: main, menus, items, next, cut: chars >= MAX_CHARS, type: document.contentType }
}
