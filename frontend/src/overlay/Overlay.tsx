import { invoke, isTauri } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent, type ReactNode } from 'react'
import { follow, START as BEGINNING, type Area, type Ask, type Command, type Look, type Toast as Shown, type Usage } from '../luna'
import type { Going } from '../api'
import type { Board } from '../board'
import { BoardView, Copy } from './Board'
import { Sign } from './Sign'
import { Director, spotBeside, spotIn, spotNear, type Mode, type View } from './director'
import { Face, SIZE as FACE } from './face'
import type { Figure } from './figure'
import { beside, crossing, type Crossing } from './journey'
import { BEAM } from './light'
import { moodOf, type Mood } from './mood'
import { glance, plan, RESTS_MS } from './roam'
import { SIZE as WAVE, Tide } from './tide'
import { Toast } from './Toast'
import { plainWords, wordAt } from './words'

/** The part of a screen she can use, in real pixels. */
interface Place { x: number; y: number; width: number; height: number; scale: number; game: boolean }
interface Spot { x: number; y: number }
/** Where she rests: a share of the free space, and a point on the screen it is on. */
interface Home { across: number; down: number; screen: Spot | null }

/** The room she needs at home, her size in each state, the part that takes clicks, her size at work, and the room below her. */
const SIZES = {
  wave: { home: WAVE.home, in: () => WAVE.home, hit: () => WAVE.home, away: WAVE.away, below: 28 },
  face: { home: FACE.home, in: FACE.in, hit: FACE.hit, away: FACE.away, below: BEAM + 8 },
}
/** Under her face. */
const STATUS: Record<Mode, string> = {
  off: 'Mic off', starting: 'Waking up', ready: 'Mic on', open: 'Go on, I’m here', hearing: 'Listening', unclear: 'Didn’t catch that',
  thinking: 'Thinking', speaking: 'Speaking', acting: 'Working', asking: 'Waiting for you', done: 'Done', problem: 'Problem', stopped: 'Stopped',
}
const HOME = 'home of luna'
const EDGE = 8
const GAP = 16
const WING = 140 + 32
const [PLANS_HIGH, LAPTOP_HIGH] = [66, 160]
const TICK_MS = 120
const LEAVES_MS = 5000 // at most, if her picture does not move
const WORD_MS = 40
const CARD_WAITS_MS = 600 // so that a click meant for what was there before answers nothing
const HOT = { plan: 80, laptop: 90, disk: 95 }

const between = (low: number, value: number, high: number) => Math.max(low, Math.min(high, value))

function readHome(): Home {
  try {
    const { across, down, screen } = JSON.parse(localStorage.getItem(HOME) ?? '') as Home
    if (across >= 0 && across <= 1 && down >= 0 && down <= 1) return { across, down, screen }
  } catch {
    // never moved
  }
  return { across: 0.5, down: 1, screen: null }
}

/** How far her middle stays from the sides, the top and the bottom. */
function margins(look: Look) {
  const { home: [width, height], below } = SIZES[look]
  return [width / 2 + EDGE, height / 2 + EDGE, height / 2 + below] as const
}

/** Where she rests in this window. */
function homeSpot({ across, down }: Home, look: Look): Spot {
  const [side, top, bottom] = margins(look)
  return {
    x: side + across * Math.max(0, innerWidth - 2 * side),
    y: top + down * Math.max(0, innerHeight - top - bottom),
  }
}

function toHome(spot: Spot, screen: Spot | null, look: Look, wide = innerWidth, high = innerHeight): Home {
  const [side, top, bottom] = margins(look)
  return {
    across: between(0, (spot.x - side) / Math.max(1, wide - 2 * side), 1),
    down: between(0, (spot.y - top) / Math.max(1, high - top - bottom), 1),
    screen,
  }
}

const PLACES: Record<string, [across: number, down: number]> = {
  top_left: [0, 0], top: [0.5, 0], top_right: [1, 0], left: [0, 0.5], center: [0.5, 0.5], right: [1, 0.5],
  bottom_left: [0, 1], bottom: [0.5, 1], bottom_right: [1, 1],
}

/** From where she is a bit to one side, or far. */
function stepped({ x, y }: Spot, { step, far }: Going): Spot {
  const [wide, high] = far ? [innerWidth * 0.4, innerHeight * 0.4] : [160, 120]
  return {
    x: x + (step === 'left' ? -wide : step === 'right' ? wide : 0),
    y: y + (step === 'up' ? -high : step === 'down' ? high : 0),
  }
}

const inside = (place: Place, x: number, y: number) =>
  x >= place.x && x < place.x + place.width && y >= place.y && y < place.y + place.height

/** Keeps its content completely on the screen, above or below a point. */
function Beside(props: { x: number; y: number; reach: number; below?: boolean; flies?: boolean; children: ReactNode }) {
  const { x, y, reach, below = false } = props
  const box = useRef<HTMLDivElement>(null)
  useLayoutEffect(() => {
    const element = box.current
    if (!element) return
    const { offsetWidth: width, offsetHeight: height } = element
    const above = y - reach - height
    const under = y + reach
    const top = below ? (under + height > innerHeight - EDGE ? above : under) : above < EDGE ? under : above
    const left = between(EDGE, x - width / 2, innerWidth - width - EDGE)
    element.style.transform = `translate(${left}px, ${between(EDGE, top, innerHeight - height - EDGE)}px)`
  })
  return (
    <div className="at" ref={box}>
      {props.children}
    </div>
  )
}

function Bar({ name, percent, limit }: { name: string; percent: number | null; limit: number }) {
  if (percent === null) return null
  return (
    <li className={percent >= limit ? 'hot' : undefined}>
      <div>
        <span>{name}</span>
        {percent}%
      </div>
      <i>
        <b style={{ width: `${Math.min(100, percent)}%` }} />
      </i>
    </li>
  )
}

function Plans({ usage }: { usage: Usage }) {
  return (
    <ul className="wing" aria-label="AI plans">
      <Bar name="ChatGPT" percent={usage.chatgpt} limit={HOT.plan} />
      <Bar name="Claude" percent={usage.claude} limit={HOT.plan} />
      {usage.chatgpt === null && usage.claude === null && <li>Known after the first answer</li>}
    </ul>
  )
}

function Laptop({ usage }: { usage: Usage }) {
  return (
    <ul className="wing right" aria-label="Laptop">
      <Bar name="CPU" percent={usage.cpu} limit={HOT.laptop} />
      <Bar name="RAM" percent={usage.ram} limit={HOT.laptop} />
      <Bar name="VRAM" percent={usage.vram} limit={HOT.laptop} />
      <Bar name="Disk" percent={usage.disk} limit={HOT.disk} />
      <li>
        <div>
          <span>Net</span>↓{usage.down} ↑{usage.up}
        </div>
      </li>
    </ul>
  )
}

/** The one thing that needs attention, if any. The processor is left out, because it jumps. */
function warning(usage: Usage | null): string | null {
  if (!usage) return null
  if ((usage.chatgpt ?? 0) >= HOT.plan) return 'ChatGPT'
  if ((usage.claude ?? 0) >= HOT.plan) return 'Claude'
  if ((usage.vram ?? 0) >= HOT.laptop) return 'VRAM'
  if (usage.ram >= HOT.laptop) return 'RAM'
  return usage.disk >= HOT.disk ? 'Disk' : null
}

const BEGINS_WITH = 140 // characters of a long text, until all of it is wanted

function Question(props: { ask: Ask; copy: boolean; answer: (yes: boolean) => void; read: () => void }) {
  const { ask, answer, read } = props
  const [ready, setReady] = useState(false)
  const [all, setAll] = useState(false)
  const long = !!ask.readable && ask.detail.length > BEGINS_WITH
  const text = long && !all ? `${ask.detail.slice(0, BEGINS_WITH).trimEnd()}…` : ask.detail
  useEffect(() => {
    const timer = setTimeout(() => setReady(true), CARD_WAITS_MS)
    return () => clearTimeout(timer)
  }, [])
  return (
    <section className={ask.readable ? 'card wide' : 'card'} data-hit role="alertdialog" aria-label={ask.title}>
      {!ask.readable && <h1>{ask.title}</h1>}
      {text && <pre>{text}</pre>}
      {all && ask.more && <pre className="more">{ask.more}</pre>}
      {(long || ask.more) && (
        <button className="all" aria-expanded={all} onClick={() => setAll(!all)}>
          {all ? 'Show less' : long ? 'Show all' : 'Details'}
        </button>
      )}
      {ask.no === undefined && !ask.readable && <p>{ask.aloud ? 'Say “yes” or “no”. I’m waiting.' : 'I’m waiting for your click.'}</p>}
      <div>
        <button className="yes" disabled={!ready} onClick={() => answer(true)}>
          {ask.yes}
        </button>
        {ask.no !== '' && (
          <button className="no" onClick={() => answer(false)}>
            {ask.no ?? 'No'}
          </button>
        )}
        {ask.readable && (
          <button className="read" onClick={read}>
            {ask.reading ? 'Stop reading' : 'Read aloud'}
          </button>
        )}
        {ask.readable && props.copy && <Copy text={ask.detail} />}
      </div>
    </section>
  )
}

/** Her words. The one she is saying is lit, and what is still to come is a little darker. */
function Words({ say, at }: { say: string; at: number }) {
  if (at < 0) return <span>{say}</span>
  return (
    <span>
      {say.split(' ').map((word, i) => (
        <span key={i} className={i === at ? 'now' : i > at ? 'next' : undefined}>
          {word}{' '}
        </span>
      ))}
    </span>
  )
}

const START: View = { mode: 'starting', say: '', stop: false, area: null, busyAt: null, sent: null, clicks: 0, ask: null }
const same = (a: View, b: View) => JSON.stringify(a) === JSON.stringify(b)

export function Overlay() {
  const canvas = useRef<HTMLCanvasElement>(null)
  const words = useRef<HTMLDivElement>(null)
  const figure = useRef<Figure | null>(null)
  const level = useRef<() => number>(() => 0) // how loud it is now, hers or yours
  const link = useRef<((command: Command) => void) | null>(null)
  const drag = useRef<{ from: Spot; moved: boolean; crossing: boolean; at: Spot | null } | null>(null)
  const [view, setView] = useState<View>(START)
  const [usage, setUsage] = useState<Usage | null>(null)
  const [voiceOn, setVoiceOn] = useState(false)
  const [outline, setOutline] = useState(BEGINNING.outline)
  const [look, setLook] = useState(BEGINNING.look)
  const sizes = SIZES[look]
  const [ROOM, TALL] = sizes.home // keeps its place whatever her size is
  const HEIGHT = sizes.in(view.mode)[1]
  const [WIDTH, HIGH] = sizes.hit(view.mode)
  const [toast, setToast] = useState<Shown | null>(null)
  const [open, setOpen] = useState(false)
  const [word, setWord] = useState(-1) // the one she is saying
  const [sentence, setSentence] = useState<string[] | null>(null) // that she is saying
  const [board, setBoard] = useState<Board | null>(null)
  const [idle, setIdle] = useState(true)
  const [watching, setWatching] = useState(BEGINNING.watching)
  const [hidden, setHidden] = useState(false)
  const [roams, setRoams] = useState(BEGINNING.roams)
  const [thought, setThought] = useState(BEGINNING.thought)
  const [place, setPlace] = useState<Place | null>(() =>
    isTauri() ? null : { x: 0, y: 0, width: innerWidth, height: innerHeight, scale: 1, game: false },
  )
  // After a start she is on the laptop again, wherever she was sent or dragged before.
  const [home, setHome] = useState(() => ({ ...readHome(), screen: null as Spot | null }))
  const [dragged, setDragged] = useState<Spot | null>(null)
  const [, redraw] = useState(0)
  const send = (command: Command) => link.current?.(command)

  // What the main window tells
  useEffect(() => {
    const director = new Director()
    let microphone = 0
    let speech: { began: number; loudness: number[]; words: string[] } | null = null
    const look = () => {
      const next = director.view(performance.now())
      setView((now) => (same(now, next) ? now : next))
    }
    const { send, close } = follow(
      (state) => {
        const { loudness = null, late = 0, text = '' } = state.saying ?? {}
        // The same words come again with every other change.
        if (!loudness) speech = null
        else if (speech?.loudness.join() !== loudness.join()) {
          speech = { began: performance.now() + 1000 * late, loudness, words: plainWords(text) }
        }
        director.update(state, performance.now())
        setUsage((now) => (JSON.stringify(now) === JSON.stringify(state.usage) ? now : state.usage))
        setVoiceOn(state.voice !== 'off')
        setOutline(state.outline)
        setLook(state.look)
        setSentence((now) => (now?.join() === speech?.words.join() ? now : (speech?.words ?? null)))
        setBoard((now) => (JSON.stringify(now) === JSON.stringify(state.board) ? now : state.board))
        setIdle(state.phase === 'idle' && !state.saying)
        setWatching((now) => (JSON.stringify(now) === JSON.stringify(state.watching) ? now : state.watching))
        setHidden(state.hidden)
        setRoams(state.roams)
        setThought((now) => (now?.id === state.thought?.id ? now : state.thought))
        setToast((now) => (now?.id === state.toast?.id ? now : state.toast))
        look()
      },
      (level) => (microphone = level),
    )
    link.current = send
    const timer = setInterval(look, TICK_MS)
    const reading = setInterval(() => {
      setWord(speech ? wordAt(speech.words, speech.loudness, Math.max(0, performance.now() - speech.began) / 1000) : -1)
    }, WORD_MS)
    level.current = () =>
      speech ? (speech.loudness[Math.floor((performance.now() - speech.began) / 50)] ?? 0) : microphone
    return () => {
      clearInterval(timer)
      clearInterval(reading)
      close()
      link.current = null
    }
  }, [])

  useEffect(() => {
    if (!canvas.current) return
    const Drawn = look === 'face' ? Face : Tide
    const drawn = new Drawn(canvas.current, () => level.current(), (x, y) => {
      // What she says flies with her.
      if (words.current) words.current.style.transform = `translate(${x}px, ${y}px)`
    })
    figure.current = drawn
    document.documentElement.dataset.look = look
    return () => {
      drawn.stop()
      figure.current = null
    }
  }, [look])

  // The screen she is on
  useEffect(() => {
    const resized = () => redraw((n) => n + 1)
    addEventListener('resize', resized)
    if (!isTauri()) return () => removeEventListener('resize', resized)
    const moved = listen<Place>('overlay-place', ({ payload }) => setPlace(payload))
    return () => {
      removeEventListener('resize', resized)
      void moved.then((stop) => stop())
    }
  }, [])

  // Where she floated to. Forgotten when she changes screens, is dragged or gets another look.
  const [roam, setRoam] = useState<Spot | null>(null)
  const [pinned, setPinned] = useState(false) // the user sent her to this place, so she stays
  // What she looks at and how she feels about it, while nothing else is going on.
  const [gaze, setGaze] = useState<Spot | null>(null)
  const [feels, setFeels] = useState<Mood | null>(null)
  const where = useRef<Spot>({ x: 0, y: 0 })
  const [gone, setGone] = useState(0) // the remark that has been shown long enough
  useEffect(() => {
    if (!thought) return
    const timer = setTimeout(() => setGone(thought.id), 7000)
    return () => clearTimeout(timer)
  }, [thought])
  const rest = dragged ?? roam ?? homeSpot(home, look)
  const main = useRef<Place | null>(null) // where she is at home if she was not sent anywhere
  const way = useRef<Crossing | null>(null) // on which she is changing screens
  const entry = useRef<Spot | null>(null) // where she comes in on the next one
  const goTo = (spot: Spot | null) => {
    if (!isTauri()) return
    void invoke<Place | null>('overlay_place', { x: spot && Math.round(spot.x), y: spot && Math.round(spot.y) })
      .then((next) => {
        if (!next) return
        if (!spot) main.current = next
        entry.current = way.current && beside(next, way.current, true)
        way.current = null
        setPlace(next)
      })
  }
  /** Out over the edge towards the other screen first. Not where nobody can see it. */
  const cross = (spot: Spot | null) => {
    const to = spot ?? (main.current && { x: main.current.x + main.current.width / 2, y: main.current.y + main.current.height / 2 })
    const from = place && { x: place.x + rest.x * place.scale, y: place.y + rest.y * place.scale }
    const found = place && from && to && !place.game && !hidden && !dragged ? crossing(place, from, to) : null
    const luna = figure.current
    way.current = found
    if (!found || !place || !luna?.leave) return goTo(spot)
    let gone = false
    const go = () => {
      if (gone) return
      gone = true
      clearTimeout(timer)
      goTo(spot)
    }
    const timer = setTimeout(go, LEAVES_MS)
    const back = luna.leave(beside(place, found, false), go)
    return () => {
      gone = true
      clearTimeout(timer)
      back()
    }
  }
  const crosses = useRef(cross)
  useLayoutEffect(() => {
    crosses.current = cross
  })
  const spot = view.area && place && (view.frame ? spotBeside(view.frame, place.scale, place) : look === 'face' ? spotNear(view.area, place.scale, place) : spotIn(view.area, place.scale))
  // She works on one screen at a time, so her window goes to the one where something happens.
  // In Developer mode she lives on the screen with the code.
  const area = board?.place?.area
  const [codeX, codeY] = area ? [Math.round((area[0] + area[2]) / 2), Math.round((area[1] + area[3]) / 2)] : []
  const [busyX, busyY] = view.busyAt ?? []
  const lives = useMemo(() => {
    if (codeX !== undefined && codeY !== undefined) return { x: codeX, y: codeY }
    return busyX !== undefined && busyY !== undefined ? { x: busyX, y: busyY } : home.screen
  }, [codeX, codeY, busyX, busyY, home.screen])
  const [sentTo, setSentTo] = useState<string | null>(null)
  const [near, setNear] = useState<Area | null>(null) // what she goes to, once her window is on its screen
  if (view.sent && view.sent.id !== sentTo) {
    const { id, area: there, to } = view.sent
    setSentTo(id)
    // After "a bit higher" she does not float away again, but after "go to the other screen" she may.
    setPinned(!!(to.place ?? to.step ?? to.near))
    setNear(to.near ? there : null)
    if (to.place || to.step || to.near) setRoam(null)
    const spot = to.place ? PLACES[to.place] : undefined
    const screen = there ? { x: Math.round((there[0] + there[2]) / 2), y: Math.round((there[1] + there[3]) / 2) } : home.screen
    if (to.step) setHome(toHome(stepped(rest, to), screen, look))
    else if (there) setHome({ across: spot?.[0] ?? home.across, down: spot?.[1] ?? home.down, screen })
  }
  if (near && place && inside(place, (near[0] + near[2]) / 2, (near[1] + near[3]) / 2)) {
    const [x, y] = spotNear(near, place.scale, place)
    setNear(null)
    setHome(toHome({ x: (x - place.x) / place.scale, y: (y - place.y) / place.scale }, home.screen, look, place.width / place.scale, place.height / place.scale))
  }
  useEffect(() => {
    if (sentTo) localStorage.setItem(HOME, JSON.stringify(home))
  }, [home, sentTo])
  const wanted = view.area ? spot && !inside(place as Place, spot[0], spot[1]) && spot.join() : `home ${lives?.x} ${lives?.y}`
  useEffect(() => {
    if (wanted === false || wanted === null) return
    if (wanted.startsWith('home')) return crosses.current(lives)
    const [x, y] = wanted.split(',').map(Number)
    return crosses.current({ x: x ?? 0, y: y ?? 0 })
  }, [wanted, lives])

  const away = spot && place && inside(place, spot[0], spot[1])
    ? { x: (spot[0] - place.x) / place.scale, y: (spot[1] - place.y) / place.scale }
    : null
  const at = away ?? rest
  const atX = at.x
  const atY = at.y
  useLayoutEffect(() => {
    where.current = { x: atX, y: atY }
  }, [atX, atY])
  const travelling = away !== null
  const [workX, workY] = view.area && place
    ? [((view.area[0] + view.area[2]) / 2 - place.x) / place.scale, ((view.area[1] + view.area[3]) / 2 - place.y) / place.scale]
    : []
  const points = view.frame !== undefined
  const held = dragged !== null
  const mood = view.mode === 'speaking' || view.mode === 'done' ? moodOf(view.say) : null
  const nothing = (view.mode === 'ready' || view.mode === 'off') && idle && !away && !view.ask && !dragged && !open && !board && !hidden
  // With nothing to do she floats around, also with the microphone off. If she may not, she closes her eyes.
  const free = nothing && roams && !pinned && !place?.game
  const dozes = nothing && (!roams || pinned)
  useEffect(() => {
    const target = workX === undefined || workY === undefined ? null : { x: workX, y: workY }
    const drifts = !travelling && !held && roam !== null
    figure.current?.show({ mode: view.mode, x: at.x, y: at.y, travelling, clicks: view.clicks, mood: mood ?? feels, target, points, held, drifts, gaze, dozes })
  }, [view.mode, view.clicks, at.x, at.y, travelling, place, mood, look, workX, workY, points, held, roam, gaze, feels, dozes])
  const screenKey = place && `${place.x} ${place.y} ${place.width} ${place.height} ${place.game}`
  useEffect(() => {
    if (!free || !place) return
    let over = false
    let timer = 0
    let leaves = 0
    const next = () => {
      timer = window.setTimeout(async () => {
        const [x, y] = isTauri() ? await invoke<[number, number]>('overlay_pointer').catch(() => [NaN, NaN]) : [NaN, NaN]
        if (over) return
        const [side, top, bottom] = margins(look)
        const on = x !== undefined && y !== undefined && inside(place, x, y)
        const found = plan(
          { left: side, top, right: innerWidth - side, bottom: innerHeight - bottom },
          on ? { x: (x - place.x) / place.scale, y: (y - place.y) / place.scale } : null,
        )
        if (found) {
          // She looks where she is going before she goes.
          setGaze(found.spot)
          leaves = window.setTimeout(() => setRoam(found.spot), 700)
          setFeels(found.why === 'watch' ? 'playful' : null)
        }
        send({ type: 'idle' })
        next()
      }, RESTS_MS[0] + Math.random() * (RESTS_MS[1] - RESTS_MS[0]))
    }
    next()
    return () => {
      over = true
      clearTimeout(timer)
      clearTimeout(leaves)
    }
  }, [free, place, look])
  // With nothing to do her eyes follow the pointer, and now and then she reacts to it or to nothing.
  useEffect(() => {
    if (!free || !place) return
    let over = false
    let eyes = 0 // until when they stay where they are
    let last: Spot | null = null
    let still = 0
    let calm = 0 // until when she does not react again
    let ends = 0
    let next = performance.now() + 15_000
    const feel = (mood: Mood, now: number) => {
      setFeels(mood)
      ends = now + 2500
      calm = now + 12_000
    }
    const timer = setInterval(async () => {
      const now = performance.now()
      if (ends && now > ends) {
        ends = 0
        setFeels(null)
      }
      if (now > next) {
        next = now + 15_000 + Math.random() * 25_000
        feel((['laugh', 'playful', 'wow', 'love'] as const)[Math.floor(Math.random() * 4)] ?? 'playful', now)
      }
      const look = () => {
        if (now < eyes) return
        eyes = now + 1200 + Math.random() * 2200
        setGaze(glance(where.current))
      }
      if (!isTauri()) return look()
      const [x, y] = await invoke<[number, number]>('overlay_pointer').catch(() => [NaN, NaN])
      if (over || x === undefined || y === undefined || Number.isNaN(x)) return
      const spot = { x: (x - place.x) / place.scale, y: (y - place.y) / place.scale }
      const moved = last ? Math.hypot(spot.x - last.x, spot.y - last.y) : 0
      last = spot
      still = moved < 3 ? still + 1 : 0
      // The pointer draws her eyes while it moves. Then she looks around by herself.
      if (still < 4) setGaze(spot)
      else look()
      if (moved > 3 && now > calm && Math.hypot(spot.x - where.current.x, spot.y - where.current.y) < 200) feel('playful', now)
    }, 500)
    return () => {
      over = true
      clearInterval(timer)
      setGaze(null)
      setFeels(null)
    }
  }, [free, place])
  useEffect(() => {
    // On another screen she comes in from the side where she left the last one.
    const from = entry.current
    entry.current = null
    if (from && !drag.current && figure.current?.enter) return figure.current.enter(from)
    setRoam(null)
    const { x, y } = drag.current?.at ?? homeSpot(readHome(), look)
    figure.current?.jump(x, y)
  }, [screenKey, look])

  // Only her controls take clicks; everything else goes to the window below.
  const told = useRef('')
  useLayoutEffect(() => {
    if (!isTauri()) return
    const frame = requestAnimationFrame(() => {
      const ratio = devicePixelRatio
      const areas = [...document.querySelectorAll('[data-hit]')].map((element): Area => {
        const box = element.getBoundingClientRect()
        return [box.left, box.top, box.right, box.bottom].map((side) => Math.round(side * ratio)) as Area
      })
      const message = { areas, held: dragged !== null }
      const text = JSON.stringify(message)
      if (text === told.current) return
      told.current = text
      void invoke('overlay_hits', message)
    })
    return () => cancelAnimationFrame(frame)
  })

  if (place?.game) {
    return (
      <>
        <canvas key="luna" ref={canvas} hidden />
        <div className={watching ? 'game watched' : 'game'} />
        <Toast toast={toast} />
      </>
    )
  }

  const sign = watching && <Sign watching={watching} pause={(pause) => send({ type: 'watch', pause })} />
  if (hidden) {
    return (
      <>
        <canvas key="luna" ref={canvas} hidden />
        {sign}
        <Toast toast={toast} />
      </>
    )
  }

  /** The pointer on the screen it is on now. Her window goes to that screen. */
  const underPointer = async () => {
    const [x, y] = await invoke<[number, number]>('overlay_pointer')
    const on = place && inside(place, x, y) ? place : ((await invoke<Place | null>('overlay_place', { x, y })) ?? place)
    if (!on) return null
    const [width, height] = [on.width / on.scale, on.height / on.scale]
    const spot = {
      x: between(ROOM / 2, (x - on.x) / on.scale, width - ROOM / 2),
      y: between(TALL / 2, (y - on.y) / on.scale, height - TALL / 2),
    }
    return { place: on, spot, home: toHome(spot, { x, y }, look, width, height) }
  }
  const down = (event: PointerEvent) => {
    event.currentTarget.setPointerCapture(event.pointerId)
    drag.current = { from: { x: event.clientX, y: event.clientY }, moved: false, crossing: false, at: null }
  }
  const move = (event: PointerEvent) => {
    const now = drag.current
    if (!now) return
    if (!now.moved && Math.hypot(event.clientX - now.from.x, event.clientY - now.from.y) < 5) return
    now.moved = true
    setOpen(false)
    setRoam(null)
    if (now.crossing) return // the pointer is still counted from the old screen
    const out = event.clientX < 0 || event.clientY < 0 || event.clientX >= innerWidth || event.clientY >= innerHeight
    if (out && isTauri()) {
      now.crossing = true
      void underPointer().catch(() => null).then((found) => {
        now.crossing = false
        if (!found || drag.current !== now) return
        now.at = found.spot
        setPlace(found.place)
        setDragged(found.spot)
      })
      return
    }
    setDragged({
      x: between(ROOM / 2, event.clientX, innerWidth - ROOM / 2),
      y: between(TALL / 2, event.clientY, innerHeight - TALL / 2),
    })
  }
  const up = (event: PointerEvent) => {
    const now = drag.current
    drag.current = null
    if (!now?.moved) return
    const spot = dragged ?? { x: event.clientX, y: event.clientY }
    const settle = (next: Home) => {
      localStorage.setItem(HOME, JSON.stringify(next))
      setHome(next)
      setDragged(null)
    }
    const here = () => settle(toHome(spot, isTauri() ? home.screen : null, look))
    if (!isTauri()) return here()
    void underPointer().then((found) => {
      if (!found) return here()
      setPlace(found.place)
      settle(found.home)
    }, here)
  }

  const calm = !travelling && view.mode !== 'asking' && !dragged
  const wide = at.x - ROOM / 2 - WING > EDGE && at.x + ROOM / 2 + WING < innerWidth - EDGE
  const wingTop = (height: number) => between(EDGE, at.y - height / 2, innerHeight - height - EDGE)
  const openMain = (usage: boolean) => {
    setOpen(false)
    if (usage) send({ type: 'usage' })
    if (isTauri()) void invoke('show_main')
  }
  const controls = (
    <div className="controls">
      <button data-hit onClick={() => send({ type: 'talk' })}>Talk</button>
      <button data-hit onClick={() => send({ type: 'voice' })}>{voiceOn ? 'Mic off' : 'Mic on'}</button>
      <button data-hit onClick={() => openMain(true)}>Usage</button>
      <button data-hit onClick={() => openMain(false)}>Window</button>
    </div>
  )
  // Another window over the code hides the column, but not while she works or answers.
  const column = board?.place && place && area && codeX !== undefined && codeY !== undefined && inside(place, codeX, codeY) && (!board.place.covered || !idle)
    ? {
        left: (area[0] - place.x) / place.scale, top: (area[1] - place.y) / place.scale,
        width: (area[2] - area[0]) / place.scale, height: (area[3] - area[1]) / place.scale,
      }
    : null
  const asked = view.ask && (
    <Question
      key={view.ask.id}
      ask={view.ask}
      copy={column !== null}
      answer={(yes) => view.ask && send({ type: 'answer', id: view.ask.id, yes })}
      read={() => view.ask && send({ type: 'read', id: view.ask.id })}
    />
  )
  // Her words are in the column then, so they are not shown twice.
  const inColumn = column !== null && view.mode === 'speaking' && board?.answer?.from === 'My answer'
  // A face alone does not tell whether the microphone is on.
  const status = (
    <>
      <svg width="14" height="16" viewBox="0 0 14 16" aria-hidden="true" className={voiceOn ? undefined : 'mute'}>
        <rect x="4.4" y="1" width="5.2" height="8.4" rx="2.6" />
        <path d="M1.6 7.6a5.4 5.4 0 0 0 10.8 0M7 13v2" />
        {!voiceOn && <path d="M1 1L13 15" />}
      </svg>
      {STATUS[view.mode]}
    </>
  )
  const alarm = calm && !open ? warning(usage) : null

  return (
    <>
      {board && (
        <BoardView
          board={board}
          column={column}
          spoken={sentence && { words: sentence, at: word }}
          question={column && view.ask?.readable ? asked : null}
          show={(show) => send({ type: 'full', show })}
        />
      )}
      {view.frame && place && away && (
        <div
          className="pointed"
          aria-hidden="true"
          style={{
            left: (view.frame[0] - place.x) / place.scale, top: (view.frame[1] - place.y) / place.scale,
            width: (view.frame[2] - view.frame[0]) / place.scale, height: (view.frame[3] - view.frame[1]) / place.scale,
          }}
        />
      )}
      <canvas key="luna" ref={canvas} aria-hidden="true" />
      {sign}
      <Toast toast={toast} />
      {!travelling && (
        <button
          className="body"
          data-hit
          style={{ left: at.x - WIDTH / 2, top: at.y - HIGH / 2, width: WIDTH, height: HIGH }}
          aria-label="Show or hide usage"
          aria-expanded={open}
          onPointerDown={down}
          onPointerMove={move}
          onPointerUp={up}
          onLostPointerCapture={up}
          onClick={(event) => {
            // A click also comes at the end of a drag.
            if (event.detail === 0 || !dragged) setOpen(!open)
          }}
        />
      )}
      {alarm && <span className="notch" style={{ left: at.x, top: at.y - HEIGHT / 2 }}>{alarm}</span>}

      {calm && open && wide && (
        <>
          {usage && (
            <>
              <div className="at" style={{ transform: `translate(${at.x - ROOM / 2 - WING}px, ${wingTop(PLANS_HIGH)}px)` }}>
                <Plans usage={usage} />
              </div>
              <div className="at" style={{ transform: `translate(${at.x + ROOM / 2 + 32}px, ${wingTop(LAPTOP_HIGH)}px)` }}>
                <Laptop usage={usage} />
              </div>
            </>
          )}
          <Beside x={at.x} y={at.y} reach={HEIGHT / 2 + GAP}>{controls}</Beside>
        </>
      )}
      {calm && open && !wide && (
        <Beside x={at.x} y={at.y} reach={HEIGHT / 2 + GAP}>
          <div className="stack">
            {controls}
            {usage && (
              <>
                <h2>AI plans</h2>
                <Plans usage={usage} />
                <h2>Laptop</h2>
                <Laptop usage={usage} />
              </>
            )}
          </div>
        </Beside>
      )}

      <div ref={words}>
        {look === 'face' && !travelling && !open && (
          <span className="status" style={{ left: at.x, top: at.y + HEIGHT / 2 + GAP }}>{status}</span>
        )}
        {asked && !(column && view.ask?.readable) && (
          <Beside x={at.x} y={at.y} reach={HEIGHT / 2 + GAP}>{asked}</Beside>
        )}
        {thought && thought.id !== gone && free && (
          <Beside x={at.x} y={at.y} reach={HEIGHT / 2 + GAP}>
            <div className="say" style={{ '--outline': `${outline}px` } as CSSProperties}>
              <span>{thought.words}</span>
            </div>
          </Beside>
        )}
        {view.say && !inColumn && !dragged && !(open && calm) && (
          <Beside x={at.x} y={at.y} reach={travelling ? sizes.away[1] / 2 + 13 : HEIGHT / 2 + GAP} below={travelling}>
            <div
              className="say"
              key={view.mode === 'acting' ? 'thinking' : view.mode}
              style={{ '--outline': `${outline}px` } as CSSProperties}
            >
              <Words say={view.say} at={view.mode === 'speaking' ? word : -1} />
              {view.stop && <button data-hit onClick={() => send({ type: 'stop' })}>Stop</button>}
            </div>
            {look === 'face' && travelling && <span className="status">{status}</span>}
          </Beside>
        )}
      </div>
    </>
  )
}
