import { useEffect, useMemo, useRef, useState } from 'react'
import { Api } from './api'
import { restartBackend, useEvents, useShellStatus, type Watching } from './backend'
import { Chat } from './Chat'
import { CloudControls } from './Cloud'
import { luna, usageOf } from './luna'
import { StatusBar } from './StatusBar'
import { UsageDialog } from './Usage'

export function App() {
  const shell = useShellStatus()
  const { connected, metrics } = useEvents(shell)
  const api = useMemo(
    () => (shell.state === 'ready' ? new Api(shell.url, shell.token) : null),
    [shell],
  )

  const [showUsage, setShowUsage] = useState(false)
  useEffect(() => luna.onCommand(({ type }) => type === 'usage' && setShowUsage(true)), [])
  useEffect(() => luna.tell({ backend: shell.state }), [shell.state])
  useEffect(() => luna.tell({ usage: metrics && usageOf(metrics) }), [metrics])

  const watching = JSON.stringify(metrics?.watching ?? null)
  useEffect(() => luna.show({ watching: JSON.parse(watching) as Watching | null }), [watching])

  const connectedNow = metrics !== null
  const [noticeId, noticeText] = [metrics?.notice?.id ?? 0, metrics?.notice?.text]
  const noticed = useRef<number | null>(null)
  useEffect(() => {
    if (!connectedNow) return
    const news = noticed.current !== null && noticed.current !== noticeId // not one from before this window opened
    noticed.current = noticeId
    if (news && noticeText) luna.toast(noticeText)
  }, [connectedNow, noticeId, noticeText])

  const services = api && metrics && { api, status: metrics.cloud, chatgpt: metrics.chatgpt }

  return (
    <div className="app">
      {services && (
        <header>
          <CloudControls {...services} />
        </header>
      )}
      {api ? (
        <Chat
          api={api}
          mode={metrics?.cloud.mode ?? null}
          permission={metrics?.permission ?? false}
          notice={metrics?.speaks_up}
          check={metrics?.check}
          reminders={metrics?.reminders}
          morning={metrics?.morning}
          developer={metrics?.developer}
          answers={services && <CloudControls {...services} page />}
        />
      ) : (
        <main className="chat">
          {shell.state === 'failed' ? (
            <div className="notice error" role="alert">
              <h1>The backend is not running</h1>
              <p>{shell.message}</p>
              <button onClick={restartBackend}>Try again</button>
            </div>
          ) : (
            <div className="notice">
              <p>Starting…</p>
            </div>
          )}
        </main>
      )}
      <StatusBar connected={connected} metrics={metrics} onOpen={() => setShowUsage(true)} />
      {showUsage && <UsageDialog metrics={metrics} onClose={() => setShowUsage(false)} />}
    </div>
  )
}
