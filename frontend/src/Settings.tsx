import { useEffect, useState, type ReactNode } from 'react'
import type { Api } from './api'
import { setStartsWithWindows, startsWithWindows } from './backend'
import { Check, Fold } from './Fold'
import { LOOKS, luna, THICKEST, THINNEST, type Look } from './luna'
import { MemoryPage } from './Memory'
import { Modal } from './Modal'
import { NightPage } from './Night'
import { PreferenceSettings } from './Preferences'
import { SpeaksUpPage } from './SpeaksUp'
import { StylePage } from './Style'
import { RecallPage } from './Recall'
import { ActionLog, ClaudeCodePage, ToolsPage } from './Tools'
import { VoicePage } from './VoiceControls'
import type { VoiceSession } from './voiceSession'
import { LearnedPage, WatchPage } from './Watch'

const PAGES = {
  general: 'General',
  voice: 'Voice',
  style: 'Personality',
  memory: 'Memory',
  tools: 'Permissions',
  claude: 'Claude Code',
  activity: 'Activity',
}
export type SettingsPage = keyof typeof PAGES

interface Props {
  api: Api
  voice: VoiceSession
  answers: ReactNode
  page: SettingsPage
  lunaShown: boolean
  onLuna: (shown: boolean) => void
  onPage: (page: SettingsPage) => void
  onClose: () => void
}

/** Every setting of the app, one page for each subject. */
export function SettingsDialog(props: Props) {
  const { api, page } = props
  return (
    <Modal title="Settings" onClose={props.onClose}>
      <div className="settings">
        <nav aria-label="Settings">
          {(Object.keys(PAGES) as SettingsPage[]).map((key) => (
            <button key={key} aria-current={key === page ? 'page' : undefined} onClick={() => props.onPage(key)}>
              {PAGES[key]}
            </button>
          ))}
          <button className="primary" onClick={props.onClose}>
            Close
          </button>
        </nav>
        <section key={page} aria-label={PAGES[page]}>
          {page === 'general' && <General {...props} />}
          {page === 'voice' && <VoicePage api={api} session={props.voice} />}
          {page === 'style' && <StylePage api={api} />}
          {page === 'memory' && (
            <>
              <MemoryPage api={api} />
              <Fold lazy title="What you want each time" about="Such as “always open Spotify at 30% volume”.">
                <PreferenceSettings api={api} />
              </Fold>
              <Fold lazy title="What she learned" about="What you meant, how you work, and how well she understood you.">
                <LearnedPage api={api} />
              </Fold>
            </>
          )}
          {page === 'tools' && <ToolsPage api={api} />}
          {page === 'claude' && (
            <>
              <ClaudeCodePage api={api} />
              <Fold lazy title="Night shift" about="A list that Claude Code works through while you sleep.">
                <NightPage api={api} />
              </Fold>
            </>
          )}
          {page === 'activity' && (
            <>
              <p>What she did, and what she may notice and keep about how you use this laptop.</p>
              <Fold lazy title="What she did" about="Every step on this laptop, and who got the result.">
                <ActionLog api={api} />
              </Fold>
              <Fold lazy title="Watch mode" about="She notices what you use, so that “this” makes sense.">
                <WatchPage api={api} />
              </Fold>
              <Fold lazy title="Perfect memory" about="Finds again what you had open.">
                <RecallPage api={api} />
              </Fold>
            </>
          )}
        </section>
      </div>
    </Modal>
  )
}

function General({ api, answers, lunaShown, onLuna }: Props) {
  const [morning, setMorning] = useState<boolean | null>(null)
  const [starts, setStarts] = useState<boolean | null>(null) // null: not known, as in a browser
  const [problem, setProblem] = useState(false)
  const [outline, setOutline] = useState(luna.outline)
  const [look, setLook] = useState(luna.look)
  const [roams, setRoams] = useState(luna.roams)
  const [aware, setAware] = useState(luna.aware)
  useEffect(() => {
    startsWithWindows().then(setStarts, () => setProblem(true))
    api.toolStatus().then((status) => setMorning(status.morning), () => undefined)
  }, [api])
  const change = (on: boolean) => {
    setProblem(false)
    setStartsWithWindows(on).then(setStarts, () => setProblem(true))
  }

  return (
    <>
      <h3>Who answers</h3>
      {answers ?? <p>Starting…</p>}
      <h3>On the screen</h3>
      <Check on={lunaShown} onChange={onLuna}>Show her over my other windows</Check>
      <Check
        on={roams}
        disabled={!lunaShown}
        onChange={(on) => setRoams((luna.roams = on))}
        hint="If not, she stays in her place and closes her eyes when there is nothing to do."
      >
        Let her move around on her own
      </Check>
      <label className="setting">
        How she looks
        <select value={look} disabled={!lunaShown} onChange={(event) => setLook((luna.look = event.target.value as Look))}>
          {Object.entries(LOOKS).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </select>
      </label>
      <h3>Start</h3>
      <Check
        on={starts ?? false}
        disabled={starts === null}
        onChange={change}
        hint="Without this window. The microphone stays off, unless you turn that on under Voice."
      >
        Start with Windows
      </Check>
      {problem && <p role="alert">Windows did not allow this.</p>}
      <Fold lazy title="When she speaks up first" about="Battery, Claude Code, unfinished work, and quiet hours.">
        <SpeaksUpPage api={api} />
      </Fold>
      <Fold title="More" about="The morning summary, her remarks, and the outline of her words.">
        <Check
          on={morning ?? false}
          disabled={morning === null}
          onChange={(on) => void api.setTools({ morning: on }).then(() => setMorning(on), () => undefined)}
          hint="Once, when you start using the laptop between 5 and 12: today’s reminders and unfinished tasks."
        >
          Tell me in the morning what the day holds
        </Check>
        <Check
          on={aware}
          disabled={!lunaShown || !roams}
          onChange={(on) => setAware((luna.aware = on))}
          hint="Sends the title of the window in use to Claude, at most every 4 minutes."
        >
          Let her remark on what I am doing
        </Check>
        <label className="setting">
          Outline around her words
          <input
            type="range"
            min={THINNEST}
            max={THICKEST}
            step={0.5}
            value={outline}
            disabled={!lunaShown}
            onChange={(event) => setOutline((luna.outline = Number(event.target.value)))}
          />
        </label>
      </Fold>
    </>
  )
}
