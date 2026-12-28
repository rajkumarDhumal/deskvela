import { afterEach, expect, test, vi } from 'vitest'
import type { Api } from './api'
import { pauseAfter, pieces, Voice } from './voice'

afterEach(() => vi.unstubAllGlobals())

const EARBUDS = 'Headset (Earbuds) (Bluetooth)'
const LAPTOP = 'Microphone Array (Realtek)'

/** Which microphones are opened when voice starts. Earbuds are the standard one of Windows. */
async function opened(wanted: string, named = true, extra = ''): Promise<string[]> {
  const used: string[] = []
  const all = [
    { deviceId: 'default', label: `Default - ${EARBUDS}` },
    { deviceId: 'e', label: EARBUDS },
    { deviceId: 'l', label: LAPTOP },
    { deviceId: 'x', label: extra },
  ]
  let names = named
  const mediaDevices = {
    enumerateDevices: async () =>
      all.map((d) => ({ ...d, kind: 'audioinput', label: names ? d.label : '' })),
    getUserMedia: async ({ audio }: { audio: { deviceId?: { exact: string } } }) => {
      names = true
      used.push(audio.deviceId?.exact ?? 'standard')
      return { getAudioTracks: () => [{ label: EARBUDS }], getTracks: () => [{ stop: () => {} }] }
    },
  }
  vi.stubGlobal('navigator', { mediaDevices })
  vi.stubGlobal('AudioContext', class {
    audioWorklet = { addModule: () => Promise.reject(new Error('the test ends here')) }
    close = async () => {}
  })
  await new Voice({} as Api, () => {}).start(wanted).catch(() => {})
  return used
}

test('the microphone of earbuds is not even opened for a moment', async () => {
  expect(await opened('')).toEqual(['l'])
  expect(await opened(LAPTOP)).toEqual(['l'])
})

test('a name that is the end of another one is not mixed up with it', async () => {
  expect(await opened('(Bluetooth)', true, '(Bluetooth)')).toEqual(['x'])
})

test('earbuds are used if the user chose them', async () => {
  expect(await opened(EARBUDS)).toEqual(['standard'])
})

test('the names may only be known after the first use', async () => {
  expect(await opened('', false)).toEqual(['standard', 'l'])
})

test('pauses are those of the backend', () => {
  // tests/backend/test_voice.py has the same numbers.
  expect(['Yes.', 'Is it?', 'This:', '(No.)', 'One'].map(pauseAfter)).toEqual([0.34, 0.42, 0.28, 0.34, 0.34])
})

/** A loudspeaker whose clock only moves when a test says so. */
function loudspeaker() {
  const sources: { start: number; end: number; stopped: boolean; over: () => void }[] = []
  const speaker = {
    now: 10,
    sources,
    context: {
      get currentTime() { return speaker.now },
      outputLatency: 0.1,
      destination: {},
      resume: async () => {},
      decodeAudioData: async () => ({ duration: 2, sampleRate: 100, getChannelData: () => new Float32Array(200) }),
      createBufferSource: () => {
        const source = {
          buffer: null, onended: () => {}, connect: () => {},
          start: (when: number) => {
            const start = when || speaker.now
            sources.push({ start, end: start + 2, stopped: false, over: () => source.onended() })
          },
          stop: () => { const last = sources.at(-1)
            if (last) last.stopped = true },
        }
        return source
      },
    },
    /** Lets time pass. Every end is reported a little late, as in reality. */
    until: async (time: number) => {
      for (const source of sources) {
        if (source.end <= speaker.now || source.end > time) continue
        speaker.now = source.end + 0.05
        source.over()
        await settle()
      }
      speaker.now = Math.max(speaker.now, time)
    },
  }
  return speaker
}
const settle = () => new Promise((done) => setTimeout(done, 5))

function speaking(slowVoice = false) {
  const speaker = loudspeaker()
  const asked: string[] = []
  const said: [string | null, number][] = []
  const api = { slowVoice, speak: async (text: string) => { asked.push(text); return new ArrayBuffer(1) } }
  const voice = new Voice(api as unknown as Api, (event) => {
    if (event.type === 'saying') said.push([event.now?.text ?? null, event.now?.late ?? 0])
  })
  Object.assign(voice, { playing: speaker.context })
  return { speaker, asked, said, voice }
}

test('the next sentences are planned while one still plays, each after exactly the right pause', async () => {
  const { speaker, said, voice } = speaking()
  const all = Promise.all(['One.', 'Two?', 'Three.'].map((text) => voice.say(text)))
  await settle()
  // Nothing has ended yet.
  const starts = speaker.sources.map((source) => source.start)
  expect(starts).toEqual([10, 12.34, 14.76].map((time) => expect.closeTo(time)))
  expect(said).toEqual([['One.', expect.closeTo(0.1)]]) // shown when it is heard, and not when it is planned
  await speaker.until(17)
  expect(await all).toEqual([true, true, true])
  expect(said.map(([text]) => text)).toEqual(['One.', null, 'Two?', null, 'Three.', null])
  expect(said[2]?.[1]).toBeCloseTo(0.39) // the rest of the pause, and the way to the ear
  speaker.now = 20
  void voice.say('Later.')
  await settle()
  expect(speaker.sources[3]?.start).toBe(20) // at once
  voice.silence()
})

test('silence also ends what is only planned', async () => {
  const { speaker, asked, said, voice } = speaking()
  const all = Promise.all(['One.', 'Two.'].map((text) => voice.say(text)))
  await settle()
  voice.silence()
  expect(await all).toEqual([false, false])
  expect(said.at(-1)?.[0]).toBeNull()
  void voice.say('Three.')
  await settle()
  expect(asked).toEqual(['One.', 'Two.', 'Three.'])
  expect(speaker.sources[2]?.start).toBe(10) // it does not wait for the others
  voice.silence()
})

const LONG = 'When the Arabs conquered Persia, they took the game with them, and through Spain and Sicily it slowly reached the rest of Europe.'

test('a slow voice gets long sentences in pieces, and a quick one gets them whole', async () => {
  const slow = speaking(true)
  void slow.voice.say(LONG)
  void slow.voice.say('It is short.')
  await settle()
  expect(slow.asked).toEqual([
    'When the Arabs conquered Persia,',
    'they took the game with them,', // short enough to be ready when the first piece ends
    'and through Spain and Sicily it slowly reached the rest of Europe.',
    'It is short.',
  ])
  slow.voice.silence()
  const quick = speaking()
  void quick.voice.say(LONG)
  await settle()
  expect(quick.asked).toEqual([LONG])
  quick.voice.silence()
})

test('pieces lose no word and are only cut between parts of a sentence', () => {
  const text = 'It was the year 1,475 when the queen became strong - which made the game faster: people loved it; they still do, and that is all there is to say about it, really.'
  for (const first of [true, false]) expect(pieces(text, first).join(' ')).toBe(text)
  expect(pieces('A sentence without any sign in it stays whole even if it is much longer than that limit is', true)).toHaveLength(1)
  expect(pieces('Well, I would say that this one should not begin with a tiny piece.', true)).toHaveLength(1)
})
