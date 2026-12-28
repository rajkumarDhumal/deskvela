export interface Conversation {
  id: string
  title: string
  updated_at: string
  story_id?: string | null
}

/** Something she remembers about the user. */
export interface Note {
  id: number // 0 while it is not saved yet
  text: string
  about: 'me' | 'people' | 'projects' | 'decisions' | 'other'
  kind: 'fact' | 'guess' | 'temporary'
  always: boolean
  until: string | null
  by_user: boolean
  sent_to: string[]
  past: boolean
}

/** What the user said, and what they meant after she had understood something else. */
export interface WatchSettings {
  enabled: boolean
  keep_days: number
  excluded_apps: string[]
  excluded_sites: string[]
  review: boolean
}

export interface SpeaksUpSettings {
  enabled: boolean
  battery: boolean
  plans: boolean
  prompts: boolean
  quiet_hours: boolean
  quiet_from: string // like 23:00
  quiet_to: string
  most_per_hour: number
}

export interface SpeaksUp extends SpeaksUpSettings {
  claude_code: boolean // the setting tools.claude_code_news
  until: string | null // the user asked for quiet
  held: string[]
  said: { at: string; say: string }[]
}

export interface Watched extends WatchSettings {
  state: 'off' | 'on' | 'paused'
  sign: { state: string; until: string | null } | null
  seen: { id: number; at: string; text: string }[]
}

/** The list for the night, and what came of it. */
export interface Night {
  running: boolean
  waits: string
  ended: string
  projects: string[]
  items: {
    id: number
    text: string
    project: string
    state: 'waiting' | 'working' | 'done' | 'needs you' | 'failed'
    note: string
    asks: string
    tests: string
  }[]
  offers: NightOffer[]
}

/** Work that waits to be taken over into the project. */
export interface NightOffer {
  project: string
  titles: string[]
  careful: string[]
  now: string
  onto: string
}

/** Perfect memory. */
export interface RecallSettings {
  enabled: boolean
  keep_days: number
}

export interface OpenedEntry {
  id: number
  first: string
  last: string
  seconds: number
  kind: 'window' | 'page'
  app: string
  title: string
  site: string
  address: string
  whole: boolean // false: the address no longer leads to exactly this page
}

export interface Recalled extends RecallSettings {
  sign: Watched['sign']
  opened: OpenedEntry[]
}

/** One week, the newest first. */
export interface Score {
  begins: string
  messages: number
  corrected: number
  repeated: number
  asked_again: number
  failed: number
  first_time: number | null // percent
}

export interface Learned {
  lessons: Lesson[]
  learned: { id: number; kind: 'habit' | 'missing'; text: string; prompt: string; state: 'waiting' | 'sent' }[]
  scores: Score[]
  tasks: { id: number; name: string; text: string }[]
  reviewed_at: string | null
}

export interface Lesson {
  id: number
  said: string
  meant: string
}

export type Amount = 'less' | 'normal' | 'more'

export interface ConversationSettings {
  profile: string
  humour: Amount
  directness: Amount
  formality: Amount
  freedom: boolean
}

export interface AppSettings {
  memory: { enabled: boolean; learn: boolean }
  conversation: ConversationSettings
}

export interface Profile {
  id: string
  name: string
  text: string
  built_in: boolean
  changed: boolean
}

export interface Prompt {
  name: string
  title: string
  text: string
  own: string // the app's text
  changed: boolean
  own_is_newer: boolean
  keep: string[] // what has to stay in it
}

export interface PromptVersion {
  id: number
  text: string | null // null: the app's text
  created_at: string
}

export type Repeats = 'once' | 'daily' | 'weekdays' | 'weekly'

export interface Reminder {
  id: number
  key: string // another one each time that it has to be told
  text: string
  when: string
  due: boolean // told, and not closed yet
  put_off: string | null // until when
  say: string
}

export interface Story {
  id: string
  name: string
  characters: string
  setting: string
  style: string
  notes: string
  conversations: string[] // oldest first
}

export interface Message {
  id: string
  role: 'user' | 'assistant'
  content: string
  status: 'complete' | 'cancelled' | 'failed'
  provider?: string | null
  model?: string | null
  actions?: Action[] // what was done to answer this question
  pictures?: string[] // their numbers, or data URLs of those just sent
}

/** What the assistant may do, and when it asks. */
export type Level = 'look' | 'everyday' | 'full'

export interface ToolChange {
  enabled?: boolean
  apps?: boolean
  claude_code_news?: boolean
  shared_view?: boolean
  self_improvement?: boolean
  developer_mode?: boolean
  morning?: boolean
  level?: Level
  browser?: boolean
  folders?: string[]
  trusted_sites?: string[]
}

export interface BrowserStatus {
  set_up: boolean
  connected: boolean
  outdated?: boolean // Brave runs an older version of the extension
  all_sites: boolean
  paused: boolean
  enabled: boolean
  trusted_sites: string[]
  /** The folder to choose in Brave. */
  extension: string
}

export type Decision = 'allow' | 'allow_reads' | 'allow_app' | 'decline'

/** Where she goes, as backend/app/tools/whereabouts.py says it. Without any of them only to another screen. */
export interface Going { place?: string; step?: 'up' | 'down' | 'left' | 'right'; far?: boolean; near?: boolean; free?: boolean }
export interface Showing { figure?: 'show' | 'hide' | null; window?: 'show' | 'hide' | null }

export interface Action {
  id: string
  tool?: string
  area?: [number, number, number, number] // where on the screen it happens, while it happens
  state: 'waiting' | 'running' | 'done' | 'failed' | 'declined' | 'stopped' | 'interrupted'
  to?: Going & Showing // what she does with herself
  summary: string
  result?: string
  /** Websites that are read just now. */
  pages?: { title: string; site: string; lines: string[]; marked: number[]; read: boolean }[]
  // Only while waiting:
  detail?: string
  title?: string // what it does in a few words
  warn?: string // the one thing to know before a yes
  notes?: string[]
  choices?: Decision[]
  image?: string | null // a data URL
  aloud?: string // the question as it is read aloud, with the words that allow it
  in_full?: string | null // with everything it is about, if the user asks for that
}

export interface LoggedAction extends Action {
  created_at: string
  approved: 0 | 1
  sent_to_cloud: 0 | 1 // to Claude
  sent_to_openai: 0 | 1
  /** 1 if the user refused to send the result. */
  withheld: 0 | 1
  spoken?: string | null // the words with which the user decided
}

/** Told to the open settings when Luna changed a text in them. */
export const INSTRUCTIONS_CHANGED = 'instructions-changed'

export interface Correction {
  heard: string // what speech recognition writes
  meant: string
}

export interface VoiceSettings {
  name: string
  voice: string // the id of one of the voices
  speed: number // of every voice without one of its own
  speeds: Record<string, number>
  precise: boolean // a second model checks what was understood
  best: boolean // the most accurate model, which needs 3.6 GB of memory
  read_answers: boolean
  read_prompts: boolean // what goes to Claude Code is read before the yes
  name_needed: boolean // whether the name has to be said first
  at_start: boolean // voice turns on together with the app
  microphone: string // its name; empty: chosen by the app
  words: string[] // names and words that are often said
  corrections: Correction[]
}

export interface MicrophoneResult {
  microphone: string
  understood: number // sentences
  of: number
  wrong_words: number // part of all, 0 to 1
  answers: number
  answers_of: number
  quiet: boolean
  misheard: { wanted: string; heard: string }[]
  enough: boolean // whether it heard enough to know the voice
}

export interface VoiceStatus extends VoiceSettings {
  recordings?: boolean // whether those of a comparison are kept
  installed: boolean
  precise_installed: boolean
  best_installed: boolean
  voices: { id: string; name: string; about: string; slow?: boolean }[]
  learned: boolean // whether the app knows the user's voice
}

/** What went to Claude Code without a question. */
export interface SentPrompt {
  id: string
  sent_at: string
  kind: string
  prompt: string
  replaced: string // what stood in the prompt before
  state: 'sending' | 'arrived' | 'unconfirmed' | 'not sent'
}

export interface ToolStatus {
  enabled: boolean
  apps: boolean
  shared_view: boolean // whether she is told with every message what is on the screen
  claude_code_news: boolean // whether the end of its work is told
  developer_mode: boolean // her answers and the work of Claude Code beside the code
  self_improvement: boolean // prompts about this app go to Claude Code without a question
  morning: boolean // whether the day is told once in the morning
  level: Level
  confirms_all: boolean // "Always ask before sending" is on, so reading is asked too
  folders: { path: string; full_path: string; usable: boolean }[]
}

/** What a value of a step can be, as JSON Schema. */
export interface Field {
  type?: string
  enum?: string[]
  anyOf?: Field[]
}

export interface Step {
  tool: string
  arguments: Record<string, unknown>
}

export interface Preference {
  id: string
  name: string
  when_opened: boolean // applies when this is opened, or when the user says its name
  text: string
  steps: Step[]
}

export interface Preferences {
  preferences: Preference[]
  tools: Record<string, { properties?: Record<string, Field> }>
}

export interface HeardName {
  id: string
  shown: string
  meant: string
}

/** A job with several steps. */
export interface Task {
  id: number
  conversation_id: string
  goal: string
  steps: { text: string; state: 'todo' | 'doing' | 'done' | 'failed' | 'skipped'; note: string }[]
  state: 'active' | 'paused' | 'done' | 'dropped'
}

export type ChatEvent =
  | { type: 'action'; action: Action }
  | { type: 'task'; task: Task }
  | { type: 'start'; conversation_id: string; question_id?: string; provider: string; model: string; reason: string }
  /** Somebody else goes on writing: ChatGPT handed the task to Claude, or got it back. */
  | { type: 'author'; provider: string; model: string; previous_status: Message['status'] }
  | { type: 'model'; model: string } // the exact name, once it is known
  | { type: 'text'; text: string }
  | { type: 'rewrite'; text: string } // the whole answer so far, made shorter
  | { type: 'thinking'; text: string }
  | {
      type: 'done'
      model: string
      stop_reason: string
      output_tokens: number
      tokens_per_second: number | null
    }
  | { type: 'error'; code: 'failed' | 'low_memory'; message: string }

export type Target = 'local' | 'cloud' | 'chatgpt' // "cloud" is Claude
export type Mode = Target | 'auto'

export interface ServiceStatus {
  enabled: boolean
  model: string
  effort: string
  confirm: 'when_needed' | 'always'
  installed: boolean
  allowance: Record<string, { used_percent: number; resets_at: number | null }> | null
}

export interface CloudStatus extends ServiceStatus {
  mode: Mode
  /** Requests that need more thought go to Opus by themselves. */
  opus_for_hard: boolean
}

export interface ChatGptStatus extends ServiceStatus {
  /** Whether it may hand hard tasks to Claude, if Claude is enabled too. */
  delegate: boolean
  also_sent: string[] // what Codex adds to every request
}

export interface CloudUsage {
  replies: number
  input_tokens: number
  output_tokens: number
  api_equivalent_usd: number
}

export interface CloudChange {
  routing?: { mode: Mode }
  cloud?: { enabled?: boolean; model?: string; effort?: string; confirm?: ServiceStatus['confirm']; opus_for_hard?: boolean }
  chatgpt?: {
    enabled?: boolean
    delegate?: boolean
    thinking?: string
    confirm?: ServiceStatus['confirm']
  }
}

/** What would be sent, shown before anything leaves the laptop. */
export interface Approval {
  target: Target
  service: string
  passes_on: boolean // ChatGPT may hand parts of it to Claude
  approval: string
  reasons: string[]
  messages: { role: 'system' | 'user' | 'assistant' | 'tool'; content: string }[]
  also_sent: string[]
}

export interface ChatOptions {
  target?: Target
  approval?: string
  story_id?: string // a new conversation in this story
  again?: boolean // answers the last question once more
  pictures?: string[] // as data URLs
  edit?: string // the text replaces this message, in a copy of the conversation
  spoken?: string // it was said, not typed: what the other speech model understood, or empty
  check?: number // Claude Code stopped while she watches it: the backend writes the message
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly code: string,
    readonly approval: Approval | null = null,
  ) {
    super(message)
  }
}

export const describe = (error: unknown) =>
  error instanceof ApiError ? error.message : 'The connection to the backend was lost.'

export class Api {
  constructor(
    private readonly url: string,
    private readonly token: string,
  ) {}

  private async request(path: string, method = 'GET', body?: unknown, signal?: AbortSignal) {
    const headers: Record<string, string> = { Authorization: `Bearer ${this.token}` }
    if (body !== undefined) headers['Content-Type'] = 'application/json'
    const init: RequestInit = { method, headers }
    if (body !== undefined) init.body = JSON.stringify(body)
    if (signal) init.signal = signal
    const response = await fetch(this.url + path, init)
    if (!response.ok) throw await toError(response)
    return response
  }

  private async get<T>(path: string): Promise<T> {
    return (await this.request(path)).json() as Promise<T>
  }

  /** All of them, or those with these words in them. */
  conversations(words = ''): Promise<Conversation[]> {
    return this.get(`/conversations${words.trim() ? `?q=${encodeURIComponent(words.trim())}` : ''}`)
  }

  async renameConversation(id: string, title: string): Promise<void> {
    await this.request(`/conversations/${id}`, 'PATCH', { title })
  }

  settings(): Promise<AppSettings> {
    return this.get('/settings')
  }

  async changeSettings(change: {
    memory?: Partial<AppSettings['memory']>
    conversation?: Partial<ConversationSettings>
    watch?: Partial<WatchSettings>
    speaks_up?: Partial<SpeaksUpSettings>
    recall?: Partial<RecallSettings>
  }): Promise<void> {
    await this.request('/settings', 'PATCH', change)
  }

  notes(words = ''): Promise<Note[]> {
    return this.get(`/memories${words.trim() ? `?q=${encodeURIComponent(words.trim())}` : ''}`)
  }

  async saveNote({ id, text, about, kind, always, until }: Note): Promise<void> {
    const body = { text, about, kind, always, until }
    await this.request(id ? `/memories/${id}` : '/memories', id ? 'PATCH' : 'POST', body)
  }

  async deleteNote(id: number): Promise<void> {
    await this.request(`/memories/${id}`, 'DELETE')
  }

  speaksUp(): Promise<SpeaksUp> {
    return this.get('/speaks-up')
  }

  /** 0 minutes: she may speak up again. */
  async beQuiet(minutes: number): Promise<void> {
    await this.request('/speaks-up/quiet', 'POST', { minutes })
  }

  async noticeTold(key: string): Promise<void> {
    await this.request('/speaks-up/told', 'POST', { key })
  }

  watched(): Promise<Watched> {
    return this.get('/watch')
  }

  /** 0 minutes: go on. */
  /** A remark of hers about the window in use, or nothing. */
  async idleRemark(): Promise<{ mood?: string; words?: string }> {
    return (await this.request('/luna/idle', 'POST', {})).json() as Promise<{ mood?: string; words?: string }>
  }

  async pauseWatching(minutes: number): Promise<void> {
    await this.request('/watch/pause', 'POST', { minutes })
  }

  opened(words = ''): Promise<Recalled> {
    return this.get(`/recall${words.trim() ? `?q=${encodeURIComponent(words.trim())}` : ''}`)
  }

  async deleteOpened(id: number): Promise<void> {
    await this.request(`/recall/${id}`, 'DELETE')
  }

  /** Of watch mode and perfect memory. Without hours: all of it. */
  async forgetWatched(hours?: number): Promise<void> {
    await this.request(`/watch${hours === undefined ? '' : `?hours=${hours}`}`, 'DELETE')
  }

  learned(): Promise<Learned> {
    return this.get('/learned')
  }

  async changeLearned(kind: 'lessons' | 'learned', id: number, text: string, prompt?: string): Promise<void> {
    await this.request(`/${kind}/${id}`, 'PATCH', prompt === undefined ? { text } : { text, prompt })
  }

  /** Without a number: all of it, also the lessons. */
  async deleteLearned(id?: number): Promise<void> {
    await this.request(`/learned${id === undefined ? '' : `/${id}`}`, 'DELETE')
  }

  night(): Promise<Night> {
    return this.get('/night')
  }

  async addNightItem(text: string, project: string): Promise<void> {
    await this.request('/night/items', 'POST', { text, project })
  }

  async removeNightItem(id: number): Promise<void> {
    await this.request(`/night/items/${id}`, 'DELETE')
  }

  async startNight(): Promise<void> {
    await this.request('/night/start', 'POST')
  }

  async stopNight(): Promise<void> {
    await this.request('/night/stop', 'POST')
  }

  async takeOverNight({ project, now, onto }: NightOffer): Promise<void> {
    await this.request('/night/take-over', 'POST', { project, now, onto })
  }

  async deleteShown(id: number): Promise<void> {
    await this.request(`/shown/${id}`, 'DELETE')
  }

  lessons(): Promise<Lesson[]> {
    return this.get('/lessons')
  }

  async deleteLesson(id: number): Promise<void> {
    await this.request(`/lessons/${id}`, 'DELETE')
  }

  async deleteAllNotes(): Promise<void> {
    await this.request('/memories', 'DELETE')
  }

  profiles(): Promise<Profile[]> {
    return this.get('/profiles')
  }

  async saveProfile(name: string, text: string, id: string | null): Promise<Profile> {
    const path = id ? `/profiles/${id}` : '/profiles'
    return (await this.request(path, id ? 'PATCH' : 'POST', { name, text })).json() as Promise<Profile>
  }

  async deleteProfile(id: string): Promise<void> {
    await this.request(`/profiles/${id}`, 'DELETE')
  }

  prompts(): Promise<Prompt[]> {
    return this.get('/prompts')
  }

  promptVersions(name: string): Promise<PromptVersion[]> {
    return this.get(`/prompts/${name}/versions`)
  }

  /** null goes back to the app's text. */
  async changePrompt(name: string, text: string | null): Promise<void> {
    await this.request(`/prompts/${name}`, 'PATCH', { text })
  }

  /** Where the file is. */
  async exportStyle(): Promise<string> {
    return ((await (await this.request('/style/export', 'POST')).json()) as { path: string }).path
  }

  async importStyle(content: unknown): Promise<{ prompts: number; profiles: number }> {
    const response = await this.request('/style/import', 'POST', content)
    return response.json() as Promise<{ prompts: number; profiles: number }>
  }

  /** Names of programs that were misheard, and what was meant. */
  heardNames(): Promise<HeardName[]> {
    return this.get('/heard-names')
  }

  async forgetName(id: string): Promise<void> {
    await this.request(`/heard-names/${encodeURIComponent(id)}`, 'DELETE')
  }

  reminders(): Promise<Reminder[]> {
    return this.get('/reminders')
  }

  async closeMorning(): Promise<void> {
    await this.request('/morning/seen', 'POST')
  }

  /** Copies the conversation up to this question and its answer, and gives the id of the copy. */
  async branch(id: string, questionId: string): Promise<string> {
    const response = await this.request(`/conversations/${id}/branch`, 'POST', { message_id: questionId })
    return ((await response.json()) as { conversation_id: string }).conversation_id
  }

  /** `at` is the time on the laptop, like 2027-01-31T18:00. */
  async addReminder(text: string, at: string, repeats: Repeats): Promise<void> {
    await this.request('/reminders', 'POST', { text, at, repeats })
  }

  async closeReminder(id: number): Promise<void> {
    await this.request(`/reminders/${id}/done`, 'POST')
  }

  async putOffReminder(id: number, minutes: number): Promise<void> {
    await this.request(`/reminders/${id}/later`, 'POST', { minutes })
  }

  async deleteReminder(id: number): Promise<void> {
    await this.request(`/reminders/${id}`, 'DELETE')
  }

  /** The job with several steps that is not finished in a conversation. */
  task(conversation: string): Promise<Task | null> {
    return this.get(`/conversations/${conversation}/task`)
  }

  async dropTask(conversation: string): Promise<void> {
    await this.request(`/conversations/${conversation}/task`, 'DELETE')
  }

  stories(): Promise<Story[]> {
    return this.get('/stories')
  }

  async saveStory({ id, name, characters, setting, style, notes }: Story): Promise<void> {
    const body = { name, characters, setting, style, notes }
    await this.request(id ? `/stories/${id}` : '/stories', id ? 'PATCH' : 'POST', body)
  }

  async deleteStory(id: string): Promise<void> {
    await this.request(`/stories/${id}`, 'DELETE')
  }

  async exportStory(id: string): Promise<string> {
    return ((await (await this.request(`/stories/${id}/export`, 'POST')).json()) as { path: string }).path
  }

  async messages(id: string): Promise<Message[]> {
    return (await this.request(`/conversations/${id}/messages`)).json() as Promise<Message[]>
  }

  /** A stored picture as a data URL. */
  async picture(id: string): Promise<string> {
    const blob = await (await this.request(`/pictures/${id}`)).blob()
    return new Promise((resolve, reject) => {
      const reader = new FileReader()
      reader.onload = () => resolve(String(reader.result))
      reader.onerror = () => reject(new ApiError('The picture could not be loaded.', 'failed'))
      reader.readAsDataURL(blob)
    })
  }

  async deleteConversation(id: string): Promise<void> {
    await this.request(`/conversations/${id}`, 'DELETE')
  }

  async setCloud(change: CloudChange): Promise<void> {
    await this.request('/settings', 'PATCH', change)
  }

  /** This month's totals by provider. */
  async cloudUsage(): Promise<Record<string, CloudUsage>> {
    const body = (await (await this.request('/cloud')).json()) as {
      this_month: Record<string, CloudUsage>
    }
    return body.this_month
  }

  async decide(actionId: string, decision: Decision): Promise<void> {
    await this.request(`/actions/${actionId}/decision`, 'POST', { decision })
  }

  async toolStatus(): Promise<ToolStatus> {
    return (await this.request('/tools')).json() as Promise<ToolStatus>
  }

  async sentPrompts(): Promise<SentPrompt[]> {
    return (await this.request('/self-improvement')).json() as Promise<SentPrompt[]>
  }

  async actionLog(): Promise<LoggedAction[]> {
    return (await this.request('/actions?limit=50')).json() as Promise<LoggedAction[]>
  }

  async preferences(): Promise<Preferences> {
    return (await this.request('/preferences')).json() as Promise<Preferences>
  }

  async savePreference({ id, name, when_opened, steps }: Preference): Promise<void> {
    const body = { name, when_opened, steps }
    await this.request(id ? `/preferences/${id}` : '/preferences', id ? 'PATCH' : 'POST', body)
  }

  async deletePreference(id: string): Promise<void> {
    await this.request(`/preferences/${id}`, 'DELETE')
  }

  async browserStatus(): Promise<BrowserStatus> {
    return (await this.request('/browser')).json() as Promise<BrowserStatus>
  }

  async setUpBrowser(): Promise<void> {
    await this.request('/browser/setup', 'POST')
  }

  async removeBrowser(): Promise<void> {
    await this.request('/browser/setup', 'DELETE')
  }

  async setTools(change: ToolChange): Promise<void> {
    await this.request('/settings', 'PATCH', { tools: change })
  }

  async voiceStatus(): Promise<VoiceStatus> {
    const status = (await (await this.request('/voice')).json()) as VoiceStatus
    this.slowVoice = status.voices.some((voice) => voice.id === status.voice && voice.slow)
    return status
  }

  async setVoice(change: Partial<VoiceSettings>): Promise<void> {
    await this.request('/settings', 'PATCH', { voice: change })
  }

  /** Deletes the recordings of the last time and loads the speech models. */
  async beginComparison(): Promise<{ sentences: string[] }> {
    return (await this.request('/voice/compare', 'POST')).json() as Promise<{ sentences: string[] }>
  }

  async addToComparison(number: number, microphone: string, sound: ArrayBuffer): Promise<void> {
    const path = `/voice/compare/${number}?microphone=${encodeURIComponent(microphone)}`
    const headers = { Authorization: `Bearer ${this.token}`, 'Content-Type': 'application/octet-stream' }
    const response = await fetch(this.url + path, { method: 'POST', headers, body: sound })
    if (!response.ok) throw await toError(response)
  }

  comparison(): Promise<MicrophoneResult[]> {
    return this.get('/voice/compare')
  }

  /** She knows the user by how this microphone sounds from now on. */
  async useComparison(microphone: string): Promise<void> {
    await this.request('/voice/compare/use', 'POST', { microphone })
  }

  async deleteComparison(): Promise<void> {
    await this.request('/voice/compare', 'DELETE')
  }

  async forgetVoice(): Promise<void> {
    await this.request('/voice/print', 'DELETE')
  }

  /** The sound, or null if there is nothing in the text that can be said. */
  /** The chosen voice needs so long that it gets long sentences in pieces. */
  slowVoice = false

  /** `wanted`: the user asked for it, so it works while voice is off too. */
  async speak(text: string, wanted = false): Promise<ArrayBuffer | null> {
    const response = await this.request('/voice/speak', 'POST', { text, wanted })
    return response.status === 204 ? null : response.arrayBuffer()
  }

  /** How a voice sounds, also while voice is off. */
  async voiceSample(voice: string, speed: number): Promise<ArrayBuffer> {
    return (await this.request('/voice/sample', 'POST', { voice, speed })).arrayBuffer()
  }

  openVoice(): WebSocket {
    const socket = new WebSocket(`${this.url.replace(/^http/, 'ws')}/voice`)
    socket.onopen = () => socket.send(JSON.stringify({ token: this.token }))
    return socket
  }

  /** Aborting the signal stops generation; the backend keeps the text written so far. */
  async *chat(
    text: string,
    conversationId: string | null,
    signal: AbortSignal,
    options: ChatOptions = {},
  ) {
    const body = { text, conversation_id: conversationId, ...options }
    const response = await this.request('/chat', 'POST', body, signal)
    if (!response.body) throw new ApiError('The backend sent an empty reply.', 'failed')
    yield* readLines(response.body)
  }
}

async function toError(response: Response): Promise<ApiError> {
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null
  const detail = body?.detail
  if (typeof detail === 'string') return new ApiError(detail, 'failed')
  if (Array.isArray(detail)) {
    const problems = (detail as { problem?: string }[]).map((d) => d.problem ?? '')
    return new ApiError(problems.join(' ').replaceAll('Value error, ', ''), 'invalid')
  }
  if (detail && typeof detail === 'object' && 'message' in detail && 'code' in detail) {
    const code = String(detail.code)
    const approval = code === 'approval_required' ? (detail as unknown as Approval) : null
    return new ApiError(String(detail.message), code, approval)
  }
  return new ApiError(`The request failed (${response.status}).`, 'failed')
}

export async function* readLines(stream: ReadableStream<Uint8Array>): AsyncGenerator<ChatEvent> {
  const reader = stream.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  try {
    for (;;) {
      const { done, value } = await reader.read()
      buffer += decoder.decode(value, { stream: !done })
      const lines = buffer.split('\n')
      buffer = lines.pop() ?? ''
      for (const line of lines) if (line) yield JSON.parse(line) as ChatEvent
      if (done) return
    }
  } finally {
    reader.releaseLock()
  }
}
