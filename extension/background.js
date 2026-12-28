// Carries out the app's commands. It decides nothing about approval, but refuses a step if the tab
// or the site is not the one named in the command.
import { step } from './act.js'
import { enterCode } from './code.js'
import { originOf, outline } from './page.js'

const HOST = 'com.personalai.relay'
const MAX_OWN_TABS = 5
const LOAD_MS = 20_000
const REST_MS = 2_000 // for pictures and trackers, once the text is there
const MAX_FRAMES = 10
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))
const cancelled = new Set()
let port = null
let ready = false // whether the app has answered on this connection
let busy = false // the app is connected to another profile
const bringing = new Set() // tabs that the app itself brings to the front

class Refused extends Error {}

/** The host without "www.", as the app names sites. Null for pages that are not web pages. */
export function siteOf(address) {
  if (!URL.canParse(address)) return null
  const url = new URL(address)
  return /^https?:$/.test(url.protocol) ? url.host.replace(/^www\./, '') : null
}

const paused = async () => Boolean((await chrome.storage.local.get('paused')).paused)

// Tabs that the assistant opened in the background. A tab the user looks at is the user's from then on.
const ownTabs = async () => (await chrome.storage.session.get('own')).own ?? []
let changes = Promise.resolve()
function changeOwnTabs(change) {
  changes = changes.then(async () => {
    const before = await ownTabs()
    const after = change(before)
    if (after !== before) await chrome.storage.session.set({ own: after })
  })
  return changes
}
const disown = (id) => changeOwnTabs((own) => (own.includes(id) ? own.filter((x) => x !== id) : own))
chrome.tabs.onActivated.addListener(({ tabId }) => {
  if (!bringing.delete(tabId)) void disown(tabId)
})
chrome.tabs.onRemoved.addListener((tabId) => void disown(tabId))

const describe = (tab, own) => ({
  id: tab.id,
  url: tab.url,
  site: siteOf(tab.url),
  title: tab.title ?? '',
  active: tab.active,
  own: own.includes(tab.id),
})

const frameOf = ({ id, state, left, top, width, height }, front) => ({
  id, front, minimized: state === 'minimized', left, top, width, height,
})

/** Tells whether the text of a page has arrived. Null if the browser does not say. */
const hasText = (id) =>
  chrome.scripting
    .executeScript({
      target: { tabId: id },
      injectImmediately: true,
      func: () => document.readyState !== 'loading' && location.href !== 'about:blank',
    })
    .then(([found]) => found?.result ?? null)
    .catch(() => null)

async function toFront(id) {
  const tab = await getTab(id)
  if (tab.active) return
  bringing.add(id)
  await chrome.tabs.update(id, { active: true })
}

/** Runs a step in one document of a tab. Null if the page went away meanwhile. */
async function inPage({ id, tab, document, number, sites, mode }, expected, change) {
  await getTab(tab)
  if (cancelled.has(id)) throw new Refused('Stopped. Nothing was done.')
  const target = { tabId: tab, documentIds: [document] }
  if (change) {
    const [there] = await chrome.scripting
      .executeScript({ target, func: () => true })
      .catch(() => [])
    if (!there) return { gone: true }
    if (cancelled.has(id)) throw new Refused('Stopped. Nothing was done.')
  }
  const args = [number, sites, expected, change, mode]
  return chrome.scripting.executeScript({ target, func: step, args }).then(
    ([found]) => found?.result ?? null,
    () => null,
  )
}

async function getTab(id) {
  const tab = await chrome.tabs.get(id).catch(() => null)
  if (!tab || tab.incognito) throw new Refused('This tab is no longer open.')
  return tab
}

const commands = {
  async hello() {
    return {
      version: chrome.runtime.getManifest().version,
      all_sites: await chrome.permissions.contains({ origins: ['https://*/*', 'http://*/*'] }),
      paused: await paused(),
      reloads: true,
    }
  },

  /** Loads the extension again from its folder, after an update of the app. */
  async reload() {
    setTimeout(() => chrome.runtime.reload(), 200) // time for the answer
    return true
  },

  async tabs() {
    await changes
    const own = await ownTabs()
    const types = { windowTypes: ['normal'] }
    const last = await chrome.windows.getLastFocused(types).catch(() => null)
    const windows = new Map(
      (await chrome.windows.getAll(types)).map((each) => [each.id, frameOf(each, each.id === last?.id)]),
    )
    return (await chrome.tabs.query({ windowType: 'normal' }))
      .filter((tab) => !tab.incognito)
      .map((tab) => ({ ...describe(tab, own), window: windows.get(tab.windowId) ?? null }))
  },

  /** The tab in front in the window that was used last. */
  async current() {
    const window = await chrome.windows.getLastFocused({ populate: true, windowTypes: ['normal'] })
    const tab = window.tabs?.find((each) => each.active && !each.incognito)
    if (!tab) throw new Refused('No tab is open.')
    await changes
    return describe(tab, await ownTabs())
  },

  /** Shows a tab to the user. Whether its window really comes to the front is up to Windows. */
  async show({ id, tab: tabId }) {
    const { windowId } = await getTab(tabId)
    if (cancelled.has(id)) throw new Refused('Stopped.')
    await chrome.tabs.update(tabId, { active: true })
    await disown(tabId) // it is there for the user now, so it is never closed to save room
    await chrome.windows.update(windowId, { focused: true })
    const window = frameOf(await chrome.windows.get(windowId), true)
    return { ...describe(await getTab(tabId), []), window }
  },

  async open({ id, url, show }) {
    if (!siteOf(url)) throw new Refused('Only web pages can be opened.')
    if (cancelled.has(id)) throw new Refused('Stopped.')
    const windows = await chrome.windows.getAll({ windowTypes: ['normal'] })
    const tab = windows.some((window) => !window.incognito)
      ? await chrome.tabs.create({ url, active: show })
      : (await chrome.windows.create({ url, focused: show })).tabs[0]
    if (!show && windows.length) {
      let old = []
      await changeOwnTabs((own) => {
        old = own.slice(0, Math.max(0, own.length + 1 - MAX_OWN_TABS))
        return [...own.slice(old.length), tab.id]
      })
      if (old.length) await chrome.tabs.remove(old).catch(() => {})
    }
    return { ...(await loaded(tab.id)), own: !show && windows.length > 0 }
  },

  async read({ tab: tabId, sites, first }) {
    let tab = await getTab(tabId)
    if (tab.discarded || tab.status === 'unloaded') {
      await chrome.tabs.reload(tabId) // the browser had put it to sleep
      await sleep(300)
      await loaded(tabId)
      tab = await getTab(tabId)
    }
    const site = siteOf(tab.url)
    if (!site || !sites.includes(site)) throw new Refused('The tab shows another site now.')
    const { protocol, hostname } = new URL(tab.url)
    const origins = [`${protocol}//${hostname}/*`]
    if (!(await chrome.permissions.contains({ origins }))) {
      return { missing: site }
    }
    await loaded(tabId, 500)
    const found = await chrome.scripting.executeScript({
      target: { tabId, allFrames: true },
      func: originOf,
    })
    const frames = []
    const others = new Set()
    let next = first
    for (const frame of found.sort((a, b) => a.frameId - b.frameId).slice(0, MAX_FRAMES)) {
      const own = siteOf(frame.result?.origin ?? '')
      if (!own || !sites.includes(own)) {
        if (own && frame.result.shown) others.add(own)
        if (frame.frameId === 0) throw new Refused('The tab shows another site now.')
        continue
      }
      const [{ result } = {}] = await chrome.scripting
        .executeScript({
          target: { tabId, documentIds: [frame.documentId] },
          func: outline,
          args: [next, sites, frame.frameId === 0 ? 3000 : 600],
        })
        .catch(() => [])
      if (!result) {
        if (frame.frameId === 0) throw new Refused('The page changed while it was read.')
        continue
      }
      next = result.next
      frames.push({ site: own, document: frame.documentId, ...result })
    }
    const now = await getTab(tabId)
    return { url: now.url, title: now.title ?? '', frames, others: [...others], next }
  },

  /** What a control is, and what a step with it would send or change. */
  async look(message) {
    const found = await inPage(message, null, null)
    if (found) return found
    // Nothing came back: either the page is another one now, or looking at it failed.
    const target = { tabId: message.tab, documentIds: [message.document] }
    const alive = await chrome.scripting.executeScript({ target, func: () => true }).catch(() => null)
    return alive ? { broken: true } : { gone: true }
  },

  async act(message) {
    const done = await inPage(message, message.expected, message.change)
    if (done?.gone || done?.changed || done?.options) return done
    await sleep(300) // time to start loading another page
    await loaded(message.tab, 1500)
    return done ?? { done: true, unknown: true }
  },

  /** Types a one-time code into the field for it. Without a value it only looks for the field. */
  async code({ id, tab, sites, value }) {
    const { url } = await getTab(tab)
    if (!sites.includes(siteOf(url))) throw new Refused('The tab shows another site now.')
    const run = (target, args) => chrome.scripting.executeScript({ target, func: enterCode, args })
    const found = (await run({ tabId: tab, allFrames: true }, [null, sites])).filter((each) => each.result)
    if (found.some((each) => each.result.payment)) return { payment: true }
    const fits = found.filter((each) => each.result.found)
    if (fits.length !== 1) return fits.length || found.some((each) => each.result.unclear) ? { unclear: true } : { none: true }
    if (value === null) return fits[0].result
    if (cancelled.has(id)) throw new Refused('Stopped. Nothing was done.')
    const [done] = await run({ tabId: tab, documentIds: [fits[0].documentId] }, [value, sites])
    return done?.result ?? { none: true }
  },

  async move({ id, tab, to }) {
    await getTab(tab)
    if (cancelled.has(id)) throw new Refused('Stopped.')
    if (to === 'back') {
      // The browser itself skips pages that were left without a real click, so the page goes back.
      const { url } = await getTab(tab)
      await chrome.scripting
        .executeScript({ target: { tabId: tab }, func: () => history.back() })
        .catch(() => {})
      for (let i = 0; i < 15 && (await getTab(tab)).url === url; i++) await sleep(100)
      if ((await getTab(tab)).url === url) throw new Refused('There is no earlier page in this tab.')
    } else {
      await toFront(tab) // pages load more only while they are visible
      await chrome.scripting.executeScript({
        target: { tabId: tab },
        args: [to === 'up' ? -1 : 1],
        func: (direction) => {
          const size = (element) => element.clientWidth * element.clientHeight
          const areas = [...document.querySelectorAll('*')].filter(
            (each) =>
              each.scrollHeight > each.clientHeight + 40 &&
              /auto|scroll/.test(getComputedStyle(each).overflowY),
          )
          const page = document.scrollingElement
          const best = areas.sort((a, b) => size(b) - size(a))[0]
          const scrolls = page && page.scrollHeight > innerHeight + 40
          const area = !scrolls && best ? best : (page ?? best)
          area?.scrollBy({ top: direction * area.clientHeight * 0.9, behavior: 'instant' })
        },
      })
    }
    await sleep(500)
    return loaded(tab, 1500)
  },
}

/** Waits until the page is loaded, but only `rest` ms longer than until its text is there. */
async function loaded(id, rest = REST_MS) {
  let end = Date.now() + LOAD_MS
  let tab = await getTab(id)
  let text = false
  while ((tab.status !== 'complete' || tab.pendingUrl) && Date.now() < end) {
    await sleep(100)
    tab = await getTab(id)
    if (!text && !tab.pendingUrl && (await hasText(id))) {
      text = true
      end = Math.min(end, Date.now() + rest)
    }
  }
  return {
    ...describe(tab, []),
    url: tab.url || tab.pendingUrl || '',
    loaded: tab.status === 'complete',
  }
}

async function answer(from, message) {
  const { id, cmd } = message
  try {
    if (!['hello', 'reload'].includes(cmd) && (await paused())) {
      throw new Refused('The user has paused the extension in the browser.')
    }
    if (!Object.hasOwn(commands, cmd)) throw new Refused('This extension is too old for that.')
    from.postMessage({ id, ok: await commands[cmd](message) })
  } catch (error) {
    if (!(error instanceof Refused)) console.error(error)
    const text = error instanceof Refused ? error.message : `The browser refused: ${error.message}`
    from.postMessage({ id, error: text })
  } finally {
    cancelled.delete(id)
  }
}

function connect() {
  if (port) return
  const mine = chrome.runtime.connectNative(HOST)
  port = mine
  ready = busy = false
  mine.onMessage.addListener((message) => {
    ready = true
    if (message.busy) busy = true
    else if (message.cancel) cancelled.add(message.cancel)
    else void answer(mine, message)
  })
  mine.onDisconnect.addListener(() => {
    void chrome.runtime.lastError // the app was not set up, or it closed
    if (port === mine) port = null
    // While another profile is connected, only the alarm tries again.
    if (!busy) setTimeout(connect, 2000)
  })
}

const report = async () => {
  const state = await commands.hello()
  if (ready) port?.postMessage({ event: 'state', ...state })
}
async function showPause() {
  await chrome.action.setBadgeText({ text: (await paused()) ? 'off' : '' })
}
chrome.storage.local.onChanged.addListener(() => void Promise.all([report(), showPause()]))
chrome.permissions.onAdded.addListener(() => void report())
chrome.permissions.onRemoved.addListener(() => void report())
// Wakes this script if the browser ended it while there was no connection.
chrome.alarms.onAlarm.addListener(connect)
chrome.runtime.onStartup.addListener(connect)
chrome.runtime.onInstalled.addListener(({ reason }) => {
  if (reason === 'install') void chrome.tabs.create({ url: 'setup.html' })
})
void chrome.alarms.create('connect', { periodInMinutes: 0.5 })
void showPause()
connect()
