import type { Api } from './api'
import type { Saying } from './luna'

export type VoiceEvent =
  | { type: 'ready'; learned: boolean }
  | { type: 'speaking'; on: boolean }
  | { type: 'saying'; now: Saying | null }
  | { type: 'level'; level: number } // of the microphone, from 0 to 1
  | Heard
  | { type: 'lesson'; done: number; learned: boolean; problem: string | null; text: string }
  | { type: 'name_lesson'; done: number; over: boolean; learned: boolean; problem: string | null }
  | { type: 'problem'; message: string }

export interface Heard {
  type: 'heard'
  text: string
  own: boolean // it was the user's voice
  maybe?: boolean // it was not clearly somebody else's, however short
  stop: boolean
  start?: number // identifies this sentence
  alone?: string // without the short piece before it
  alone_other?: string | null // what else was understood there
  joined?: number | null // the start of that piece, if it is a part of the text
  ended?: boolean // false: it sounds as if it stopped in the middle
  more?: boolean // the user was talking again when this was understood
  other?: string | null // what the other speech model understood
  message: string | null // what was said after the name; empty if only the name was said
  question?: string
  decision?: 'allow' | 'allow_reads' | 'allow_app' | 'decline' | null
  unclear?: 'words' | 'voice' | null
  aloud?: string // what to say if the answer did not count
}

type Instruction =
  | { type: 'question'; id: string }
  | { type: 'no_question' }
  | { type: 'learn' }
  | { type: 'learn_name' }
  | { type: 'stop_learning' }

/** How loud each 1/20 of a second is, compared with the loudest. */
function loudnessOf(buffer: AudioBuffer): number[] {
  const sound = buffer.getChannelData(0)
  const step = Math.max(1, Math.round(buffer.sampleRate / 20))
  const levels: number[] = []
  for (let start = 0; start < sound.length; start += step) {
    let sum = 0
    for (let i = start; i < start + step; i += 4) sum += (sound[i] ?? 0) ** 2
    levels.push(Math.sqrt((4 * sum) / step))
  }
  const loudest = Math.max(...levels, 0.001)
  return levels.map((level) => Math.round((100 * level) / loudest) / 100)
}

/** The silence after a sentence, in seconds. The same numbers are in backend/app/voice/speaking.py. */
export function pauseAfter(text: string): number {
  const end = text.replace(/[\s"'”’)\]*_]+$/, '').slice(-1)
  return { '?': 0.42, ':': 0.28, ',': 0.18, ';': 0.25 }[end] ?? 0.34
}

// Characters that a slow voice gets for the first sound, the second and all others. Each piece has to be
// made while the ones before it are heard.
const PIECES = [35, 75, 110]
const SHORTEST = 25

/** Cuts a long sentence between its parts, so that a slow voice is ready in time. */
export function pieces(text: string, first: boolean, number = first ? 0 : 2): string[] {
  const longest = PIECES[Math.min(number, 2)] as number
  if (text.length <= longest) return [text]
  let cut = -1
  for (const match of text.matchAll(/[,;:](?=\s)|\s[–—](?=\s)/g)) {
    const end = match.index + match[0].length
    if (end < SHORTEST || text.length - end < SHORTEST) continue
    if (cut >= 0 && end > longest) break
    cut = end // the last one that fits, or else the first
  }
  return cut < 0 ? [text] : [text.slice(0, cut), ...pieces(text.slice(cut).trim(), false, number + 1)]
}

// Cleaned sound is understood worse. The backend evens out the loudness itself.
const AS_IT_IS = { echoCancellation: true, noiseSuppression: false, autoGainControl: false }

const HEADSET = /hands-?free|headset|bluetooth/i

/** Whether using this microphone makes all other sound worse. */
export const isHeadset = (label: string) => HEADSET.test(label)

export async function microphones(): Promise<MediaDeviceInfo[]> {
  const devices = await navigator.mediaDevices.enumerateDevices()
  // Windows lists the standard device a second time under these two names.
  return devices.filter(
    (d) => d.kind === 'audioinput' && !['default', 'communications'].includes(d.deviceId),
  )
}

/** The name of the standard microphone of Windows; empty if it is not known yet. */
export async function standardMicrophone(): Promise<string> {
  const devices = await navigator.mediaDevices.enumerateDevices()
  const standard = devices.find((d) => d.kind === 'audioinput' && d.deviceId === 'default')
  // Its label is the name behind a word such as "Default - ".
  const fitting = (await microphones()).filter((d) => d.label && standard?.label.endsWith(d.label))
  return fitting.reduce((best, d) => (d.label.length > best.length ? d.label : best), '')
}

/** The microphone to use instead of the standard one of Windows, if any. Without a choice, that is only
 *  for Bluetooth headphones: while their microphone is in use, all sound has telephone quality. */
export function pickMicrophone(
  found: MediaDeviceInfo[],
  wanted: string,
  standard: string,
): MediaDeviceInfo | undefined {
  const chosen = wanted && found.find((d) => d.label === wanted)
  if (chosen) return chosen.label === standard ? undefined : chosen
  return HEADSET.test(standard) ? found.find((d) => !HEADSET.test(d.label)) : undefined
}

export interface Recording {
  /** What each microphone has heard since the last time, as 16-bit sound. */
  take: () => { microphone: string; sound: ArrayBuffer }[]
  stop: () => void
}

const NO_MICROPHONE = /stereo ?mix|virtual|line[ -]?in/i
const MOST_AT_ONCE = 3

/** Records with all of them at the same time. */
export async function recordAll(found: MediaDeviceInfo[]): Promise<Recording> {
  const ends: (() => void)[] = []
  const heard: { microphone: string; packets: Int16Array[] }[] = []
  const stop = () => ends.splice(0).forEach((end) => end())
  try {
    for (const device of found.filter((d) => d.label && !NO_MICROPHONE.test(d.label)).slice(0, MOST_AT_ONCE)) {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { ...AS_IT_IS, deviceId: { exact: device.deviceId } } })
      ends.push(() => stream.getTracks().forEach((track) => track.stop()))
      const context = new AudioContext({ sampleRate: 16000 })
      ends.push(() => void context.close())
      await context.audioWorklet.addModule('/recorder.js')
      const recorder = new AudioWorkletNode(context, 'recorder', { numberOfOutputs: 0 })
      const one = { microphone: device.label, packets: [] as Int16Array[] }
      recorder.port.onmessage = ({ data }: MessageEvent<Int16Array>) => {
        one.packets.push(data)
        if (one.packets.length > 300) one.packets.shift() // 30 seconds
      }
      context.createMediaStreamSource(stream).connect(recorder)
      heard.push(one)
    }
    if (!heard.length) throw new Error('No microphone was found.')
  } catch (error) {
    stop()
    throw error
  }
  return {
    take: () =>
      heard.flatMap((one) => {
        const packets = one.packets.splice(0)
        const sound = new Int16Array(packets.reduce((sum, packet) => sum + packet.length, 0))
        let at = 0
        for (const packet of packets) {
          sound.set(packet, at)
          at += packet.length
        }
        return sound.length ? [{ microphone: one.microphone, sound: sound.buffer }] : []
      }),
    stop,
  }
}

/** Three soft tones, also while voice is off. */
export function chime(): void {
  const context = new AudioContext()
  const begin = context.currentTime + 0.05
  ;[660, 880, 1100].forEach((frequency, i) => {
    const start = begin + i * 0.22
    const tone = context.createOscillator()
    const volume = context.createGain()
    tone.frequency.value = frequency
    volume.gain.setValueAtTime(0.0001, start)
    volume.gain.exponentialRampToValueAtTime(0.2, start + 0.02)
    volume.gain.exponentialRampToValueAtTime(0.0001, start + 0.6)
    tone.connect(volume).connect(context.destination)
    tone.start(start)
    tone.stop(start + 0.65)
  })
  setTimeout(() => void context.close(), 2500)
}

let sample: AudioContext | null = null

/** Plays a sound on its own. A new one ends the one before. */
export async function playSample(load: () => Promise<ArrayBuffer>): Promise<void> {
  void sample?.close()
  const context = new AudioContext() // made right after the click, or it may stay silent
  sample = context
  const over = () => {
    if (sample === context) sample = null
    if (context.state !== 'closed') void context.close()
  }
  try {
    const buffer = await context.decodeAudioData(await load())
    if (sample !== context) return
    const source = context.createBufferSource()
    source.buffer = buffer
    source.connect(context.destination)
    source.onended = over
    source.start()
  } catch (error) {
    const replaced = sample !== context
    over()
    if (!replaced) throw error
  }
}

/** Plays sounds one after another while voice is off. The next one is loaded during the one before. */
export function playAll(loads: (() => Promise<ArrayBuffer | null>)[]): { over: Promise<void>; stop: () => void } {
  const context = new AudioContext()
  let stopped = false
  let end = () => {}
  const over = (async () => {
    let next = loads[0]?.()
    for (let i = 0; i < loads.length && !stopped; i++) {
      const data = await next
      next = loads[i + 1]?.()
      next?.catch(() => null) // told when it is its turn
      if (!data || stopped) continue
      const source = context.createBufferSource()
      source.buffer = await context.decodeAudioData(data)
      source.connect(context.destination)
      const ended = new Promise<void>((done) => (source.onended = end = () => done()))
      if (!stopped) {
        source.start()
        await ended
      }
    }
  })().finally(() => void context.close())
  return {
    over,
    stop: () => {
      stopped = true
      end()
    },
  }
}

/** The microphone and the loudspeaker. The backend understands what is said. */
export class Voice {
  private socket: WebSocket | null = null
  private stream: MediaStream | null = null
  private recording: AudioContext | null = null
  private playing: AudioContext | null = null
  private sounding = new Set<() => void>() // ends each sound that plays or will
  private fetching: Promise<unknown> = Promise.resolve()
  private placing: Promise<unknown> = Promise.resolve()
  private queue: Promise<unknown> = Promise.resolve()
  private left = 0 // pieces that are not said yet
  private starting = 0 // raised by every start and stop, to end a start that is outdated
  private loudest = 0.02 // of the microphone lately, because microphones differ a lot
  private next = 0 // when the pause after the sentence before is over, by the clock of `playing`
  private round = 0 // raised to drop everything that is still to be said

  constructor(
    private readonly api: Api,
    private readonly onEvent: (event: VoiceEvent) => void,
  ) {}

  /** Returns the name of the microphone that is used. */
  async start(microphone: string): Promise<string> {
    const start = ++this.starting
    // Made here, right after the click, because sound may only start after one.
    // With more sound in store than usual, or it crackles while the next sentence is being made.
    const playing = new AudioContext({ latencyHint: 'playback' })
    let stream: MediaStream | null = null
    let recording: AudioContext | null = null
    const outdated = () => start !== this.starting
    const discard = () => {
      stream?.getTracks().forEach((track) => track.stop())
      void recording?.close()
      void playing.close()
    }
    try {
      stream = await this.open(microphone)
      if (outdated()) {
        discard()
        return ''
      }
      recording = new AudioContext({ sampleRate: 16000 })
      await recording.audioWorklet.addModule('/recorder.js')
      if (outdated()) {
        discard()
        return ''
      }
    } catch (error) {
      discard()
      if (outdated()) return ''
      throw error
    }
    this.stream = stream
    this.recording = recording
    this.playing = playing
    this.next = 0
    this.listen(stream, recording)
    return stream.getAudioTracks()[0]?.label ?? ''
  }

  private async open(microphone: string): Promise<MediaStream> {
    const common = AS_IT_IS
    const request = (device?: MediaDeviceInfo) =>
      navigator.mediaDevices.getUserMedia({
        audio: device ? { ...common, deviceId: { exact: device.deviceId } } : common,
      })
    // Opening the microphone of Bluetooth headphones changes all sound, even for a moment. So the
    // right one is found before any is opened, if the names are known already.
    const known = await standardMicrophone()
    if (known) return request(pickMicrophone(await microphones(), microphone, known))
    const standard = await request()
    // The names are only known after the permission was given.
    const label = standard.getAudioTracks()[0]?.label ?? ''
    const chosen = pickMicrophone(await microphones(), microphone, label)
    if (!chosen) return standard
    standard.getTracks().forEach((track) => track.stop())
    return request(chosen)
  }

  private listen(stream: MediaStream, recording: AudioContext): void {
    const recorder = new AudioWorkletNode(recording, 'recorder', { numberOfOutputs: 0 })
    recording.createMediaStreamSource(stream).connect(recorder)
    const socket = this.api.openVoice()
    this.socket = socket
    let ready = false // sound from before that would only wait
    socket.onmessage = ({ data }) => {
      const event = JSON.parse(String(data)) as VoiceEvent
      if (event.type === 'ready') ready = true
      this.onEvent(event)
    }
    const lost = () => {
      if (this.socket === socket) this.onEvent({ type: 'problem', message: 'Listening ended.' })
    }
    socket.onclose = lost
    stream.getAudioTracks()[0]?.addEventListener('ended', lost) // it was unplugged
    recorder.port.onmessage = ({ data }: MessageEvent<Int16Array<ArrayBuffer>>) => {
      if (!ready || socket.readyState !== WebSocket.OPEN) return
      socket.send(data.buffer)
      const level = Math.sqrt(data.reduce((sum, sample) => sum + sample * sample, 0) / data.length) / 32768
      this.loudest = Math.max(level, this.loudest * 0.995, 0.005)
      this.onEvent({ type: 'level', level: level / this.loudest })
    }
  }

  stop(): void {
    this.starting++
    this.silence()
    const socket = this.socket
    this.socket = null
    socket?.close()
    this.stream?.getTracks().forEach((track) => track.stop())
    void this.recording?.close()
    void this.playing?.close()
    this.stream = this.recording = this.playing = null
  }

  tell(instruction: Instruction): void {
    if (this.socket?.readyState === WebSocket.OPEN) this.socket.send(JSON.stringify(instruction))
  }

  /** Says this after everything before it. True if it was said to the end. */
  async say(text: string): Promise<boolean> {
    const parts = this.api.slowVoice ? pieces(text, this.left === 0) : [text]
    return (await Promise.all(parts.map((part) => this.sayPiece(part)))).every(Boolean)
  }

  private sayPiece(text: string): Promise<boolean> {
    const round = this.round
    const dropped = () => round !== this.round
    this.left++
    // One after another, so that nothing long is still being prepared after "stop".
    const sound = this.fetching.then(() => (dropped() ? null : this.api.speak(text)))
    this.fetching = sound.catch(() => null)
    // Planned while the one before still plays, so that nothing can delay it.
    const placed = this.placing.then(async () => {
      const data = await sound
      return dropped() || !data ? null : this.place(data, text)
    })
    this.placing = placed.catch(() => null)
    const said = this.queue.then(async () => {
      const place = await placed
      if (!place || dropped()) return false
      this.onEvent({ type: 'saying', now: { text, loudness: place.loudness, late: place.late() } })
      const played = await place.ended
      this.onEvent({ type: 'saying', now: null })
      return played && !dropped()
    })
    const finished = said.catch(() => false) // the text is on the screen anyway
    this.queue = finished
    void finished.then(() => this.left--)
    return finished
  }

  /** Resolves when everything was said. */
  async quiet(): Promise<void> {
    let last
    while (last !== this.queue) {
      last = this.queue
      await last
    }
  }

  silence(): void {
    this.round++
    this.next = 0
    this.sounding.forEach((end) => end())
  }

  /** A short tone: "I heard you". */
  beep(): void {
    if (!this.playing) return
    const start = this.playing.currentTime
    const tone = this.playing.createOscillator()
    const volume = this.playing.createGain()
    tone.frequency.value = 660
    volume.gain.setValueAtTime(0.12, start)
    volume.gain.exponentialRampToValueAtTime(0.001, start + 0.18)
    tone.connect(volume).connect(this.playing.destination)
    tone.start(start)
    tone.stop(start + 0.2)
  }

  /** Plans it right after the pause of the one before, by the clock of the sound. */
  private async place(data: ArrayBuffer, text: string) {
    const round = this.round
    const context = this.playing
    const buffer = await context?.decodeAudioData(data)
    if (!context || !buffer || round !== this.round) return null
    void context.resume() // Windows may have suspended it, for example after a change of device
    const wait = Math.max(0, this.next - context.currentTime)
    const start = context.currentTime + wait
    this.next = start + buffer.duration + pauseAfter(text)
    const source = context.createBufferSource()
    source.buffer = buffer
    source.connect(context.destination)
    const ended = new Promise<boolean>((done) => {
      const over = (played: boolean) => {
        clearTimeout(timer)
        this.sounding.delete(stop)
        done(played)
      }
      const stop = () => {
        source.stop()
        over(false)
      }
      // A closed or suspended context never reports the end.
      const timer = setTimeout(stop, (wait + buffer.duration) * 1000 + 1500)
      this.sounding.add(stop)
      source.onended = () => over(true)
    })
    source.start(wait ? start : 0)
    const late = () => Math.max(0, start - context.currentTime) + (context.outputLatency || 0)
    return { ended, late, loudness: loudnessOf(buffer) }
  }
}
