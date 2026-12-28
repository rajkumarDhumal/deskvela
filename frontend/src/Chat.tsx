import { useCallback, useEffect,
  useEffectEvent, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from 'react'
import {
  ApiError,
  INSTRUCTIONS_CHANGED,
  describe,
  type Action,
  type Api,
  type Approval,
  type ChatOptions,
  type Conversation,
  type Message,
  type Mode,
  type Story,
  type Task,
} from './api'
import { GUIDE } from './overlay/director'
import { boardWish, replyOf, sourcesOf, workOf, type Board } from './board'
import { newChat } from './newchat'
import { type Metrics, onHidden, onTalkShortcut, quitApp, restartApp, showMain } from './backend'
import { ApprovalDialog } from './Cloud'
import { luna, PERMISSION, type Ask, type Toast as ToastText } from './luna'
import { ImprovingLine, MODE_CHANGED, sentAlone } from './Improving'
import { Toast } from './overlay/Toast'
import { Markdown } from './Markdown'
import { SettingsDialog, type SettingsPage } from './Settings'
import { DueReminders, LATER_MINUTES, MorningCard, RemindersDialog, useReminders } from './Reminders'
import { TaskPlan } from './TaskPlan'
import { Chosen, LOOK, MOST, picturesIn, Shown, toPicture } from './pictures'
import { useSpeaksUp } from './SpeaksUp'
import { StoriesDialog } from './Stories'
import { ActionCard } from './Tools'
import { TALK_KEYS, useVoice, VoiceLine } from './VoiceControls'
import { PREVIEW, VoiceSession } from './voiceSession'

const SERVICES: Record<string, string> = { 'claude-cli': 'Claude', 'chatgpt-codex': 'ChatGPT' }
const PRIVACY = {
  off: 'Nothing is sent. Choose ChatGPT or Claude above to start.',
  cloud: 'Your messages are sent to Claude, over the internet.',
  chatgpt: 'Your messages are sent to ChatGPT, over the internet. If you allowed it, hard tasks go to Claude too.',
}

type Phase = 'idle' | 'waiting' | 'thinking' | 'writing' | 'approval' | 'tool'

const LUNA_HIDDEN = 'luna is hidden'
const TOLD_HIDDEN = 'told-hidden'

// Only where nothing was lost and nothing is at stake.
const DONE = ['Done.', 'Done. Try not to look impressed.', 'Done. Next?', 'Done. I’ll pretend it was hard.']

const newId = () => crypto.randomUUID()

// What she does for herself, which is no work for the user.
const QUIET = new Set(['remember', 'recall', 'forget_memory', 'story_notes', 'conversation_style', 'speech_corrections', 'show_yourself', 'move_yourself'])
// What backend/app/tools/microphone.py calls its two steps. The microphone itself is held here.
const MIC_ON = 'Turn the microphone on'
const MIC_OFF = 'Turn the microphone off'
const SELF = 'show_yourself'

function stopActions(message: Message): Message {
  if (!message.actions) return message
  const open = (a: Action) => a.state === 'waiting' || a.state === 'running'
  const actions = message.actions.map((a) => (open(a) ? { ...a, state: 'stopped' as const } : a))
  return { ...message, actions }
}

const NONE: NonNullable<Metrics['reminders']> = []
const REMINDER = 'reminder ' // before its number, in Luna's window
const MORNING = 'morning'

export function Chat(props: { api: Api; mode: Mode | null; permission?: boolean; notice?: Metrics['speaks_up']; check?: Metrics['check']; reminders?: Metrics['reminders']; morning?: Metrics['morning']; developer?: Metrics['developer']; answers?: ReactNode }) {
  const { api, mode, permission = false, notice, reminders = NONE, morning, developer = null, answers } = props
  // The backend also knows a local model, which the interface does not offer (D43).
  const service = mode === 'cloud' || mode === 'chatgpt' ? mode : null
  const [conversations, setConversations] = useState<Conversation[]>([])
  const [currentId, setCurrentId] = useState<string | null>(null)
  const [messages, setMessages] = useState<Message[]>([])
  const [draft, setDraft] = useState('')
  const [phase, setPhase] = useState<Phase>('idle')
  const [speed, setSpeed] = useState<string | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const [approval, setApproval] = useState<(Approval & { text: string; options: ChatOptions }) | null>(null)
  const [story, setStory] = useState<{ id: string; name: string } | null>(null) // the one that is played now
  const [toast, setToast] = useState<ToastText | null>(null)
  const [task, setTask] = useState<Task | null>(null) // the plan of a longer job
  const [dialog, setDialog] = useState<'stories' | 'reminders' | null>(null)
  const [words, setWords] = useState('') // searched in the conversations
  const [renaming, setRenaming] = useState<{ id: string; title: string } | null>(null)
  const [editing, setEditing] = useState<string | null>(null) // the message that is written anew
  const [pictures, setPictures] = useState<string[]>([]) // that go with the message
  const [copied, setCopied] = useState<string | null>(null)
  const [writer, setWriter] = useState<string | null>(null) // the service that is writing now
  const running = useRef<AbortController | null>(null)
  // The conversation the user last asked to see. Undefined until the last one was opened at the start
  const wanted = useRef<string | null | undefined>(undefined)
  const list = useRef<HTMLOListElement>(null)
  const box = useRef<HTMLTextAreaElement>(null)
  const chooser = useRef<HTMLInputElement>(null)
  const follow = useRef(true)
  const busy = phase !== 'idle'
  const [voice] = useState(() => new VoiceSession(api, (level) => luna.level(level)))
  const voiceState = useVoice(voice)
  const [page, setPage] = useState<SettingsPage | null>(null) // of the settings
  const [question, setQuestion] = useState('')
  // For Developer mode: the newest answer, of her or of Claude Code, and whether all of it is shown
  const reply = developer && replyOf(messages)
  const theirs = developer?.work?.answer ?? null
  const [known, setKnown] = useState({ reply: '', theirs: '', from: 'My answer' as NonNullable<Board['answer']>['from'] })
  if (developer && ((reply?.id ?? '') !== known.reply || (theirs?.id ?? '') !== known.theirs)) {
    const finished = theirs !== null && theirs.id !== known.theirs
    const from = finished && (known.reply !== '' || !reply) ? 'Claude Code' : (reply?.id ?? '') !== known.reply ? 'My answer' : known.from
    setKnown({ reply: reply?.id ?? '', theirs: theirs?.id ?? '', from })
  }
  const newest: Board['answer'] =
    known.from === 'Claude Code' && theirs ? { ...theirs, from: 'Claude Code' } : reply ? { ...reply, from: 'My answer' } : null
  const [fullFor, setFullFor] = useState<string>()
  const full = newest !== null && fullFor === newest.id // so a new answer closes it
  const [hidden, setHidden] = useState(() => localStorage.getItem(LUNA_HIDDEN) === 'yes') // chosen in the settings
  const [left, setLeft] = useState(false) // she was told to hide, until she is called or the app starts again
  const [windowGone, setWindowGone] = useState(false)
  const showFigure = (shown: boolean) => {
    localStorage.setItem(LUNA_HIDDEN, shown ? 'no' : 'yes')
    setHidden(!shown)
    setLeft(false)
  }
  const comeBack = () => showFigure(true)

  const refresh = useCallback(() => {
    api.conversations(words).then(setConversations, (error: unknown) => setProblem(describe(error)))
  }, [api, words])

  useEffect(() => refresh(), [refresh])
  useEffect(() => () => running.current?.abort(), [])

  useEffect(() => {
    // Follow new text only while the user is at the bottom.
    if (follow.current && list.current) list.current.scrollTop = list.current.scrollHeight
  }, [messages, phase])

  const open = async (id: string | null, played: { id: string; name: string } | null = null) => {
    if (busy) return
    voice.interrupt()
    await show(id, played)
  }

  const show = async (id: string | null, played: { id: string; name: string } | null = null) => {
    wanted.current = id
    setProblem(null)
    setSpeed(null)
    try {
      const loaded = id ? await api.messages(id) : []
      const planned = id ? await api.task(id).catch(() => null) : null
      if (wanted.current !== id) return // another conversation was opened meanwhile
      follow.current = true
      setCurrentId(id)
      setStory(played)
      setMessages(loaded)
      setTask(planned)
      stopEditing()
    } catch (error) {
      setProblem(describe(error))
    }
  }

  // The app goes on where the user was. A story is left out, because she cannot do anything there.
  const goOn = useEffectEvent((all: Conversation[]) => {
    const last = all.find((c) => !c.story_id)
    if (last && wanted.current === undefined && !running.current) void show(last.id)
  })
  useEffect(() => {
    api.conversations('').then(goOn, () => {}) // the list tells about a problem
  }, [api])

  const remove = async (conversation: Conversation) => {
    if (!window.confirm(`Delete "${conversation.title}"? This cannot be undone.`)) return
    try {
      await api.deleteConversation(conversation.id)
      if (conversation.id === currentId) await open(null)
      refresh()
    } catch (error) {
      setProblem(describe(error))
    }
  }

  const dropTask = async () => {
    if (!task) return
    try {
      await api.dropTask(task.conversation_id)
      setTask(null)
    } catch (error) {
      setProblem(describe(error))
    }
  }

  const openListed = async ({ id, story_id }: Conversation) => {
    const all = story_id ? await api.stories().catch(() => []) : []
    await open(id, story_id ? { id: story_id, name: all.find((s) => s.id === story_id)?.name ?? 'Story' } : null)
  }

  const rename = async () => {
    if (!renaming) return
    const { id, title } = renaming
    setRenaming(null)
    if (!title.trim() || title === conversations.find((c) => c.id === id)?.title) return
    await api.renameConversation(id, title).catch((error: unknown) => setProblem(describe(error)))
    refresh()
  }

  const play = async ({ id, name, conversations: parts }: Story, fresh: boolean) => {
    setDialog(null)
    await open(fresh ? null : (parts.at(-1) ?? null), { id, name })
  }

  const stopEditing = () => {
    if (editing) {
      setDraft('')
      setPictures([])
    }
    setEditing(null)
  }

  const edit = async (message: Message) => {
    try {
      const kept = await Promise.all(
        (message.pictures ?? []).map((p) => (p.startsWith('data:') ? p : api.picture(p))),
      )
      setEditing(message.id)
      setDraft(message.content)
      setPictures(kept)
      box.current?.focus()
    } catch (error) {
      setProblem(describe(error))
    }
  }

  const addPictures = async (files: Blob[]) => {
    if (!files.length) return
    setProblem(pictures.length + files.length > MOST ? `At most ${MOST} pictures fit in one message.` : null)
    try {
      const added = await Promise.all(files.slice(0, MOST - pictures.length).map(toPicture))
      setPictures((all) => [...all, ...added].slice(0, MOST))
    } catch {
      setProblem('This picture could not be opened.')
    }
  }

  const branch = async (message: Message) => {
    const answered = messages.slice(0, messages.indexOf(message)).findLast((m) => m.role === 'user')
    if (!currentId || busy || !answered) return
    try {
      const played = story
      await open(await api.branch(currentId, answered.id), played)
      refresh()
    } catch (error) {
      setProblem(describe(error))
    }
  }

  const copy = (message: Message) => {
    navigator.clipboard.writeText(message.content).then(
      () => setCopied(message.id),
      () => setProblem('This could not be copied.'),
    )
  }

  const send = async (options: ChatOptions = {}, input = draft) => {
    let text = input.trim() || (options.pictures?.length ? LOOK : '')
    if (!text || busy) return
    const wish = developer && Object.keys(options).every((key) => key === 'spoken') ? boardWish(text) : null
    if (wish && (wish === 'show' ? newest : full)) {
      setFullFor(wish === 'show' ? newest?.id : undefined)
      setDraft((typed) => (typed.trim() === text ? '' : typed))
      return
    }
    const first = Object.keys(options).some((key) => key !== 'spoken') ? null : newChat(text)
    if (first !== null) {
      setDraft((typed) => (typed.trim() === text ? '' : typed))
      await open(null)
      if (!first) {
        luna.moment('done', 'New chat.')
        voice.say('New chat.')
        return
      }
      text = first
    }
    const into = first === null ? currentId : null
    if (!service) {
      const reason = mode ? 'Choose ChatGPT or Claude at the top first.' : 'The app is still starting. Please try again.'
      setProblem(reason)
      voice.say(reason)
      return
    }
    const controller = new AbortController()
    running.current = controller
    const asked = options.again ? messages.findLast((m) => m.role === 'user') : undefined
    const replaced = options.edit ? messages.findIndex((m) => m.id === options.edit) : -1
    let questionId = asked?.id ?? newId()
    if (story && !into && first === null) options = { ...options, story_id: story.id }
    let replyId = newId() // the message that is being written
    let written = false // whether it has text yet
    let accepted = false // the backend stores the message once it accepts it
    const patchReply = (change: (reply: Message) => Message) => {
      const id = replyId
      setMessages((all) => all.map((m) => (m.id === id ? change(m) : m)))
    }

    const reader = voice.newReply()
    const did = new Map<string, Action>()
    let failure: string | null = null

    const showAction = (action: Action) => {
      const alone = sentAlone(action)
      if (alone) setToast(luna.toast(alone))
      if (action.tool === 'self_improvement') window.dispatchEvent(new Event(MODE_CHANGED))
      did.set(action.id, action)
      if (action.state === 'running' && action.summary === MIC_ON) void voice.start()
      if (action.tool === 'custom_instructions' && action.state === 'done') window.dispatchEvent(new Event(INSTRUCTIONS_CHANGED))
      if (action.tool === SELF && action.state === 'done') {
        if (action.to?.figure === 'show') comeBack()
        if (action.to?.window === 'show') showMain(true)
      }
      reader?.end() // before the question, not after its answer
      if (action.state === 'waiting') voice.ask(action.id, action.aloud ?? action.summary, action.in_full)
      else voice.settled(action.id)
      setPhase(action.state === 'waiting' ? 'approval' : action.state === 'running' ? 'tool' : 'thinking')
      setMessages((all) =>
        all.map((m) => {
          if (m.id !== questionId) return m
          const known = m.actions ?? []
          const seen = known.some((a) => a.id === action.id)
          return {
            ...m,
            actions: seen ? known.map((a) => (a.id === action.id ? action : a)) : [...known, action],
          }
        }),
      )
    }

    follow.current = true
    if (options.pictures) setPictures([])
    setDraft((typed) => (typed.trim() === text ? '' : typed)) // a spoken message leaves it alone
    closePreview()
    setWriter(null)
    setProblem(null)
    setSpeed(null)
    setQuestion(text)
    setPhase('waiting')
    setTask((old) => (old?.state === 'done' ? null : old))
    setMessages((all) => [
      ...(asked ? all.slice(0, all.indexOf(asked)) : replaced >= 0 ? all.slice(0, replaced) : all),
      asked ?? { id: questionId, role: 'user', content: text, status: 'complete', pictures: options.pictures ?? [] },
      { id: replyId, role: 'assistant', content: '', status: 'complete' },
    ])
    try {
      for await (const event of api.chat(text, into, controller.signal, options)) {
        if (event.type === 'start') {
          accepted = true
          if (options.edit) {
            setEditing(null)
            setTask(null) // it belongs to the old conversation
          }
          setWriter(SERVICES[event.provider] ?? null)
          patchReply((reply) => ({ ...reply, provider: event.provider, model: event.model }))
          const [shown, stored] = [questionId, event.question_id] // editing needs the stored one
          if (stored) {
            questionId = stored
            setMessages((all) => all.map((m) => (m.id === shown ? { ...m, id: stored } : m)))
          }
          wanted.current = event.conversation_id
          setCurrentId(event.conversation_id)
          refresh()
        } else if (event.type === 'author') {
          const { provider, model, previous_status } = event
          setWriter(SERVICES[provider] ?? null)
          setPhase('thinking')
          reader?.end()
          if (written) {
            patchReply((reply) => ({ ...reply, status: previous_status }))
            replyId = newId()
            written = false
            const next = { id: replyId, role: 'assistant' as const, content: '', status: 'complete' as const }
            setMessages((all) => [...all, next])
          }
          patchReply((reply) => ({ ...reply, provider, model }))
        } else if (event.type === 'model') patchReply((reply) => ({ ...reply, model: event.model }))
        else if (event.type === 'action') showAction(event.action)
        else if (event.type === 'task') setTask(event.task)
        else if (event.type === 'thinking') setPhase('thinking')
        else if (event.type === 'text') {
          setPhase('writing')
          written = true
          reader?.add(event.text)
          patchReply((reply) => ({ ...reply, content: reply.content + event.text }))
        } else if (event.type === 'rewrite') {
          written = event.text !== ''
          reader?.drop() // what was left out is not said either
          voice.hush()
          patchReply((reply) => ({ ...reply, content: event.text }))
        } else if (event.type === 'done') {
          patchReply((reply) => ({ ...reply, model: event.model }))
          if (event.tokens_per_second) setSpeed(`${event.tokens_per_second} tokens/s`)
          if (event.stop_reason === 'length' || event.stop_reason === 'max_tokens') {
            setProblem('The reply was cut off at the length limit.')
          }
        } else {
          patchReply((reply) => ({ ...reply, status: 'failed' }))
          failure = event.message
          voice.say(event.message)
          setProblem(event.message)
        }
      }
    } catch (error) {
      voice.dropQuestion() // its end is not reported any more
      if (controller.signal.aborted) {
        patchReply((reply) => ({ ...reply, status: 'cancelled' }))
        // The connection is closed, so the end of an open action is not reported any more.
        setMessages((all) => all.map((m) => (m.id === questionId ? stopActions(m) : m)))
      } else {
        patchReply((reply) => ({ ...reply, status: 'failed' }))
        if (!accepted) {
          if (!asked) {
            setMessages((all) => (replaced >= 0 ? messages : all.filter((m) => m.id !== questionId)))
            setDraft((typed) => (typed.trim() ? typed : text))
            if (options.pictures) setPictures(options.pictures)
          }
        }
        if (error instanceof ApiError && error.approval) {
          const { service, reasons } = error.approval
          setApproval({ ...error.approval, text, options })
          voice.ask(
            PREVIEW,
            `Send this to ${service}? ${reasons.join(' ')} The screen shows what would be sent.`,
          )
        } else {
          failure = describe(error)
          setProblem(failure)
          voice.say(failure)
        }
      }
    } finally {
      reader?.end()
      // An empty reply carries no information; the notice below explains what happened.
      setMessages((all) => all.filter((m) => m.role === 'user' || m.content))
      running.current = null
      setPhase('idle')
      if (asked && !written && currentId) {
        // The answer before is still there.
        await api.messages(currentId).then((all) => wanted.current === currentId && setMessages(all), () => {})
      }
      const steps = [...did.values()].filter((step) => !QUIET.has(step.tool ?? ''))
      if (controller.signal.aborted) luna.moment('stopped', 'Stopped.')
      else if (failure) luna.moment('problem', failure)
      else if (steps.length && steps.every((step) => step.state === 'done')) {
        const serious = steps.some((step) => step.tool?.startsWith('delete'))
        luna.moment('done', (!serious && DONE[Math.floor(Math.random() * DONE.length)]) || 'Done.')
      }
      refresh()
      const ended = voice.replyEnded()
      // Only now, or the end of the answer could not be heard.
      const hides = [...did.values()].findLast((step) => step.tool === SELF && step.state === 'done')?.to
      if (!controller.signal.aborted && hides) {
        void ended.then(() => {
          if (hides.figure === 'hide') setLeft(true)
          if (hides.window === 'hide') showMain(false)
        })
      }
      if (!controller.signal.aborted && steps.some((step) => step.summary === MIC_OFF && step.state === 'done')) {
        void ended.then(() => voice.stop())
      }
      if (!controller.signal.aborted && steps.some((step) => step.tool === 'restart_app' && step.state === 'done')) {
        void ended.then(() => {
          if (running.current) return // the user went on talking
          voice.comeBack()
          restartApp()
        })
      }
    }
  }

  const stop = () => {
    voice.interrupt()
    running.current?.abort()
  }
  const closePreview = () => {
    setApproval(null)
    voice.settled(PREVIEW)
  }
  const sendApproved = () => {
    if (!approval) return
    void send({ ...approval.options, target: approval.target, approval: approval.approval }, approval.text)
  }

  const steps = messages.findLast((m) => m.role === 'user')?.actions ?? []
  useEffect(() => {
    voice.connect({
      busy,
      waits: steps.at(-1)?.tool === GUIDE && steps.at(-1)?.state === 'running',
      send: (text, other) => void send({ ...(pictures.length ? { pictures } : {}), spoken: other ?? '' }, text),
      stop,
      preview: (allowed) => (allowed ? sendApproved() : closePreview()),
    })
  })
  useEffect(() => {
    void voice.startWithApp()
    return () => voice.stop()
  }, [voice])

  useEffect(() => onTalkShortcut(() => void voice.talk()), [voice])

  // What Luna's own window shows, and what is clicked there
  const waiting = steps.find((a) => a.state === 'waiting')
  const aloud = voiceState.phase === 'on' && voiceState.learned
  const detail = waiting?.detail ?? ''
  let ask: Ask | null = null
  if (waiting) {
    const yes = waiting.tool?.startsWith('delete') ? 'Yes, delete' : 'Yes'
    const title = waiting.title || waiting.summary
    const most = 6000
    const text = detail.length > most ? `${detail.slice(0, most)}…\nThe rest is in my window.` : detail
    if (waiting.in_full) {
      // Only its text: the user wants no words around it.
      ask = { id: waiting.id, title: `${title}?`, detail: text, yes, aloud, readable: true, reading: voiceState.reading }
    } else {
      // One short question. Whoever wants to know more opens the rest.
      const more = [title === waiting.summary ? '' : waiting.summary, text, ...(waiting.notes ?? []).filter((note) => note !== waiting.warn)]
      ask = { id: waiting.id, title: `${title}?`, detail: waiting.warn ?? '', more: more.filter(Boolean).join('\n\n'), yes, aloud }
    }
  } else if (approval) {
    const text = 'My window shows exactly what would be sent.'
    ask = { id: PREVIEW, title: `Send this to ${approval.service}?`, detail: text, yes: 'Yes, send it', aloud }
  } else if (reminders[0] && !busy) {
    const { id, say } = reminders[0]
    ask = { id: `${REMINDER}${id}`, title: say, detail: '', yes: 'Done', no: `In ${LATER_MINUTES} minutes`, aloud: false }
  } else if (morning && !busy) {
    ask = { id: MORNING, title: 'Good morning', detail: morning.lines.join('\n'), yes: 'OK', no: '', aloud: false }
  }
  // Hidden, and without this window, a question could not be seen.
  const outOfSight = (hidden || left) && !(ask && windowGone)
  useEffect(() => luna.show({ hidden: outOfSight }), [outOfSight])
  useEffect(() => {
    // The icon near the clock brings both back.
    const back = () => {
      if (windowGone) setLeft(false)
      setWindowGone(false)
    }
    addEventListener('focus', back)
    return () => removeEventListener('focus', back)
  }, [windowGone])
  const last = steps.at(-1)
  const current = messages.at(-1)
  const seen = JSON.stringify({
    phase, writer, question, ask, voice: voiceState.phase, learned: voiceState.learned,
    hearing: voiceState.hearing, open: voiceState.open || (aloud && !voiceState.nameNeeded),
    saying: voiceState.saying,
    writing: current?.role === 'assistant' ? current.content.slice(-400) : '',
    step: last ? { id: last.id, tool: last.tool ?? '', summary: last.summary, state: last.state, area: last.area, to: last.to } : null,
  })
  useEffect(() => luna.tell(JSON.parse(seen) as object), [seen])
  const sources = sourcesOf(steps, !!developer)
  const shown = JSON.stringify(
    (developer || sources.length > 0) && ({
      place: developer?.place ?? null,
      // Her own plan comes first while she works on it.
      work: busy && task?.state === 'active' ? workOf(task) : (developer?.work ?? null),
      answer: developer ? newest : null,
      full,
      sources,
      researching: busy && phase !== 'writing',
    } satisfies Board),
  )
  useEffect(() => luna.tell({ board: (JSON.parse(shown) || null) as Board | null }), [shown])
  useEffect(() => {
    luna.tell({ permission })
    if (permission) voice.say(PERMISSION)
  }, [voice, permission])
  const talking = voiceState.hearing || voiceState.open || voiceState.saying !== null
  useSpeaksUp(api, notice, busy || approval !== null || talking, (text) => voice.say(text))
  useReminders(reminders, (text) => voice.say(text))
  const [morningKey, morningText] = [morning?.key, morning?.say]
  useEffect(() => {
    if (morningKey && morningText) voice.say(morningText)
  }, [voice, morningKey, morningText])
  const closeMorning = () => {
    api.closeMorning().catch((error: unknown) => setProblem(describe(error)))
  }
  const settle = (id: number, done: boolean) => {
    const change = done ? api.closeReminder(id) : api.putOffReminder(id, LATER_MINUTES)
    change.catch((error: unknown) => setProblem(describe(error)))
  }
  const { missed, problem: voiceProblem } = voiceState
  useEffect(
    () =>
      onHidden(() => {
        setWindowGone(true)
        if (localStorage.getItem(TOLD_HIDDEN)) return
        localStorage.setItem(TOLD_HIDDEN, 'yes')
        luna.moment('done', 'I’m still here. To quit, use my icon near the clock.')
      }),
    [],
  )
  useEffect(() => {
    if (missed) luna.moment('unclear', missed.say)
  }, [missed])
  useEffect(() => {
    if (voiceProblem) luna.moment('problem', voiceProblem)
  }, [voiceProblem])
  useEffect(() =>
    luna.onCommand((command) => {
      if (command.type === 'stop') stop()
      else if (command.type === 'talk') void voice.talk()
      else if (command.type === 'voice') void (voiceState.phase === 'off' ? voice.start() : voice.stop())
      else if (command.type === 'watch') api.pauseWatching(command.pause ? 10 : 0).catch((error: unknown) => setProblem(describe(error)))
      else if (command.type === 'idle') {
        if (luna.aware) api.idleRemark().then(({ mood, words }) => words && luna.think(mood ?? 'playful', words), () => undefined)
      }
      else if (command.type === 'full') setFullFor(command.show ? newest?.id : undefined)
      else if (command.type === 'read') {
        if (command.id === ask?.id) voice.toggleReading()
      } else if (command.type === 'answer' && command.id === ask?.id) {
        if (command.id.startsWith(REMINDER)) return settle(Number(command.id.slice(REMINDER.length)), command.yes)
        if (command.id === MORNING) return closeMorning()
        if (command.id === PREVIEW) return command.yes ? sendApproved() : closePreview()
        const choice = command.yes ? waiting?.choices?.find((c) => c !== 'decline') : 'decline'
        if (choice) api.decide(command.id, choice).catch((error: unknown) => setProblem(describe(error)))
      }
    }),
  )

  // Claude Code stopped while she watches it, so she has a look as soon as nothing else runs.
  const checked = useRef(0)
  useEffect(() => {
    const { check } = props
    if (!check || check === checked.current || busy || !service) return
    checked.current = check
    void send({ check }, 'Checking on Claude Code.')
  })

  const lastQuestion = messages.findLast((m) => m.role === 'user')
  const canRepeat = !busy && currentId !== null && !!lastQuestion && !lastQuestion.actions?.length
  const needsLesson = voiceState.phase === 'on' && !voiceState.learned
  const shownPage = page ?? (needsLesson ? 'voice' : null)
  const sendDraft = () => {
    const options: ChatOptions = editing ? { edit: editing } : {}
    void send(pictures.length ? { ...options, pictures } : options)
  }
  const onSubmit = (event: FormEvent) => {
    event.preventDefault()
    sendDraft()
  }
  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      sendDraft()
    }
  }

  return (
    <div className="workspace">
      <Toast toast={toast} />
      <nav className="sidebar" aria-label="Conversations">
        <button onClick={() => void open(null)} disabled={busy}>
          New conversation
        </button>
        <input
          type="search"
          aria-label="Search the conversations"
          placeholder="Search"
          value={words}
          onChange={(event) => setWords(event.target.value)}
        />
        <ul>
          {conversations.map((c) => (
            <li key={c.id} className={c.id === currentId ? 'current' : undefined}>
              {renaming?.id === c.id ? (
                <input
                  className="open"
                  aria-label="New title"
                  autoFocus
                  maxLength={120}
                  value={renaming.title}
                  onChange={(event) => setRenaming({ id: c.id, title: event.target.value })}
                  onBlur={() => void rename()}
                  onKeyDown={(event) => {
                    if (event.key === 'Enter') void rename()
                    if (event.key === 'Escape') setRenaming(null)
                  }}
                />
              ) : (
                <button
                  className="open"
                  onClick={() => void openListed(c)}
                  disabled={busy}
                  aria-current={c.id === currentId ? 'true' : undefined}
                  title={c.story_id ? `Story: ${c.title}` : c.title}
                >
                  {c.story_id && <i aria-label="Story">✦ </i>}
                  {c.title}
                </button>
              )}
              <button
                className="delete"
                onClick={() => setRenaming({ id: c.id, title: c.title })}
                disabled={busy}
                aria-label={`Rename ${c.title}`}
              >
                ✎
              </button>
              <button
                className="delete"
                onClick={() => void remove(c)}
                disabled={busy}
                aria-label={`Delete ${c.title}`}
              >
                ×
              </button>
            </li>
          ))}
        </ul>
        <button onClick={() => setDialog('reminders')}>Reminders</button>
        <button onClick={() => setDialog('stories')}>Stories</button>
        <button onClick={() => setPage('general')}>Settings</button>
        <button title="Closing the window only hides it" onClick={quitApp}>
          Quit
        </button>
      </nav>
      {dialog === 'reminders' && <RemindersDialog api={api} onClose={() => setDialog(null)} />}
      {dialog === 'stories' && (
        <StoriesDialog
          api={api}
          onPlay={(chosen, fresh) => void play(chosen, fresh)}
          onDeleted={(gone) => {
            if (gone.id === story?.id) void open(null)
            refresh()
          }}
          onClose={() => setDialog(null)}
        />
      )}
      {shownPage && (
        <SettingsDialog
          api={api}
          voice={voice}
          answers={answers}
          page={shownPage}
          lunaShown={!hidden && !left}
          onLuna={showFigure}
          onPage={setPage}
          onClose={() => {
            setPage(null)
            if (needsLesson) voice.stop()
          }}
        />
      )}

      <main
        className="chat"
        onDragOver={(event) => event.preventDefault()}
        onDrop={(event) => {
          event.preventDefault()
          void addPictures(picturesIn(event.dataTransfer))
        }}
      >
        {story && <p className="story-line">Story: {story.name}</p>}
        {messages.length === 0 ? (
          <div className="notice">
            <h1>{story ? 'How does it begin?' : 'What’s on your mind?'}</h1>
            {mode && <p>{PRIVACY[service ?? 'off']}</p>}
          </div>
        ) : (
          <ol
            className="messages"
            ref={list}
            onScroll={(event) => {
              const box = event.currentTarget
              follow.current = box.scrollHeight - box.scrollTop - box.clientHeight < 40
            }}
          >
            {messages.map((m, index) => (
              <li key={m.id} className={m.role}>
                <span className="visually-hidden">{m.role === 'user' ? 'You' : 'Assistant'}</span>
                {m.pictures && m.pictures.length > 0 && (
                  <div className="pictures">
                    {m.pictures.map((picture, number) => (
                      <Shown key={number} api={api} source={picture} />
                    ))}
                  </div>
                )}
                {m.role === 'user' ? (
                  <div className="text">{m.content}</div>
                ) : (
                  <Markdown text={m.content} />
                )}
                {m.actions && m.actions.length > 0 && (
                  <ul className="action-list" aria-label="Actions">
                    {m.actions.map((action) => (
                      <ActionCard key={action.id} api={api} action={action} reading={voiceState.reading} onRead={() => voice.toggleReading()} />
                    ))}
                  </ul>
                )}
                {m.provider && SERVICES[m.provider] && (
                  <em className="tag">
                    {SERVICES[m.provider]} ({m.model})
                  </em>
                )}
                {m.role === 'assistant' && m.content && !(busy && m === messages.at(-1)) && (
                  <span className="message-actions">
                    <button onClick={() => copy(m)}>{copied === m.id ? 'Copied' : 'Copy'}</button>
                    {canRepeat && m === messages.at(-1) && (
                      <button onClick={() => void send({ again: true }, lastQuestion.content)}>Answer again</button>
                    )}
                    {!busy && currentId && messages[index + 1]?.role !== 'assistant' && (
                      <button title="Go on from here in a copy. This conversation stays as it is." onClick={() => void branch(m)}>
                        Branch
                      </button>
                    )}
                  </span>
                )}
                {m.role === 'user' && !busy && currentId && (
                  <span className="message-actions">
                    <button
                      onClick={() => void edit(m)}
                    >
                      Edit
                    </button>
                  </span>
                )}
                {m.status === 'cancelled' && <em className="tag">Stopped</em>}
                {m.status === 'failed' && m.content && <em className="tag">Incomplete</em>}
              </li>
            ))}
          </ol>
        )}

        {task && (
          <TaskPlan
            task={task}
            busy={busy}
            onGoOn={() => void send({}, 'Go on with the plan.')}
            onDrop={() => void dropTask()}
          />
        )}

        {morning && <MorningCard lines={morning.lines} onClose={closeMorning} />}
        <DueReminders due={reminders} onDone={(id) => settle(id, true)} onLater={(id) => settle(id, false)} />
        <div className="below">
          <p className="phase" role="status">
            {phase === 'waiting' && (writer ? `Sent to ${writer}, waiting for the answer…` : 'Sending…')}
            {phase === 'approval' && 'Waiting for your decision. Nothing happens until you allow it.'}
            {phase === 'tool' && 'Working…'}
            {phase === 'thinking' && (writer ? `${writer} is thinking…` : 'Thinking…')}
            {phase === 'idle' && speed}
          </p>
          <ImprovingLine api={api} />
          <VoiceLine state={voiceState} />
          {problem && (
            <div className="problem" role="alert">
              <span>{problem}</span>
            </div>
          )}
          {editing && (
            <p className="editing">
              You are changing an earlier message. What came after it stays in the old conversation.
              <button onClick={stopEditing}>Cancel</button>
            </p>
          )}
          <Chosen pictures={pictures} onRemove={(index) => setPictures((all) => all.filter((_, i) => i !== index))} />
          <form onSubmit={onSubmit}>
            <textarea
              ref={box}
              aria-label="Message"
              placeholder="Write a message"
              rows={Math.min(8, draft.split('\n').length + 1)}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={onKeyDown}
              onPaste={(event) => {
                const files = picturesIn(event.clipboardData)
                if (!files.length) return
                event.preventDefault()
                void addPictures(files)
              }}
              autoFocus
            />
            <input
              ref={chooser}
              type="file"
              accept="image/*"
              multiple
              hidden
              aria-label="Choose pictures"
              onChange={(event) => {
                void addPictures([...(event.target.files ?? [])])
                event.target.value = '' // so that the same one can be chosen again
              }}
            />
            <button
              type="button"
              title="Add a picture. You can also paste it or drop it here."
              disabled={pictures.length >= MOST}
              onClick={() => chooser.current?.click()}
            >
              Picture
            </button>
            <button
              type="button"
              aria-pressed={voiceState.phase !== 'off'}
              title={voiceState.phase === 'off' ? `Turn on voice, or press ${TALK_KEYS} and talk` : 'Turn off voice'}
              onClick={() => (voiceState.phase === 'off' ? void voice.start() : voice.stop())}
            >
              Voice
            </button>
            {busy ? (
              <button type="button" onClick={stop}>
                Stop
              </button>
            ) : (
              <button type="submit" className="primary" disabled={!draft.trim() && !pictures.length}>
                {service === 'cloud' ? 'Send to Claude' : service ? 'Send to ChatGPT' : 'Send'}
              </button>
            )}
          </form>
        </div>
      </main>
      {approval && (
        <ApprovalDialog
          approval={approval}
          onSend={sendApproved}
          onCancel={closePreview}
        />
      )}
    </div>
  )
}
