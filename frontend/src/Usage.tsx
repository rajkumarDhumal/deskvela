import { useEffect, useRef, useState } from 'react'
import type { ServiceStatus } from './api'
import type { Metrics } from './backend'
import { Modal } from './Modal'

const PLAN_LIMIT = 80 // percent; from here on it is marked
const LAPTOP_LIMIT = 90
const DISK_LIMIT = 95
const READINGS = 45 // of the network, one every two seconds
const WINDOWS: Record<string, string> = { five_hour: '5 hours', seven_day: 'Week', thirty_day: 'Month' }

const gb = (mb: number) => (mb / 1024).toFixed(1)

function resets(at: number | null, now: number): string {
  if (!at) return ''
  const minutes = Math.max(0, Math.round((at * 1000 - now) / 60_000))
  if (minutes < 60) return ` · resets in ${minutes} min`
  if (minutes < 24 * 60) return ` · resets in ${Math.floor(minutes / 60)} h ${minutes % 60} min`
  return ` · resets ${new Date(at * 1000).toLocaleDateString(undefined, { weekday: 'long', day: 'numeric', month: 'short' })}`
}

function Plan({ name, status, now }: { name: string; status: ServiceStatus; now: number }) {
  const windows = Object.entries(status.allowance ?? {})
  return (
    <section className="plan">
      <h3>{name} plan</h3>
      {windows.map(([key, { used_percent, resets_at }]) => (
        <div key={key} className={used_percent >= PLAN_LIMIT ? 'hot' : undefined}>
          <p>
            <span>
              {WINDOWS[key] ?? key}
              {resets(resets_at, now)}
            </span>
            <b>
              {Math.round(used_percent)}%{used_percent >= PLAN_LIMIT && ' · High'}
            </b>
          </p>
          <i>
            <b style={{ width: `${Math.min(100, used_percent)}%` }} />
          </i>
        </div>
      ))}
      {!windows.length && (
        <p>{status.enabled ? `Known after ${name} has answered once.` : `${name} is turned off.`}</p>
      )}
    </section>
  )
}

function Tank(props: { name: string; percent: number; note: string; limit?: number }) {
  const { name, percent, note, limit = LAPTOP_LIMIT } = props
  const high = percent >= limit
  const height = Math.max(4, Math.min(100, percent))
  return (
    <div className={high ? 'tank hot' : 'tank'}>
      <div role="img" aria-label={`${name} ${percent} percent`}>
        <svg viewBox="0 0 150 100" preserveAspectRatio="none" style={{ height: `${height}%` }} aria-hidden="true">
          <path d="M0 6q19-9 38 0t37 0t38 0t37 0V100H0z" />
        </svg>
      </div>
      <strong>{percent}%</strong>
      <span>{name}</span>
      <em>{high ? `${note} · Nearly full` : note}</em>
    </div>
  )
}

const line = (values: number[], top: number) =>
  values.map((v, i) => `${i ? 'L' : 'M'}${(150 * i) / (READINGS - 1)} ${95 - (85 * v) / top}`).join('')

function Network({ history }: { history: { down: number; up: number }[] }) {
  const last = history.at(-1) ?? { down: 0, up: 0 }
  const top = Math.max(1, ...history.flatMap(({ down, up }) => [down, up]))
  return (
    <div className="tank">
      <div role="img" aria-label="Download and upload of the last minute and a half">
        <svg viewBox="0 0 150 100" preserveAspectRatio="none" aria-hidden="true">
          <path className="down" d={line(history.map(({ down }) => down), top)} />
          <path className="up" d={line(history.map(({ up }) => up), top)} />
        </svg>
      </div>
      <strong>
        {last.down.toFixed(last.down < 10 ? 1 : 0)} <small>Mb/s</small>
      </strong>
      <span>Network</span>
      <em>Down solid · up {last.up.toFixed(1)} Mb/s dashed</em>
    </div>
  )
}

/** Luna's word on it, only when there is something to say. */
function remark({ gpu, ram_used_mb, ram_total_mb, disk_percent = 0, cloud, chatgpt }: Metrics): string | null {
  const used = (status: ServiceStatus) => Math.max(0, ...Object.values(status.allowance ?? {}).map((w) => w.used_percent))
  if (gpu && gpu.vram_used_mb / gpu.vram_total_mb >= LAPTOP_LIMIT / 100) {
    return 'Your graphics memory is nearly full. Something is hogging it, and for once it isn’t me.'
  }
  if (ram_used_mb / ram_total_mb >= LAPTOP_LIMIT / 100) return 'Memory is nearly full. Closing a few browser tabs usually helps.'
  if (disk_percent >= DISK_LIMIT) return 'The disk is nearly full. It has been collecting things again.'
  for (const [name, status] of [['ChatGPT', chatgpt], ['Claude', cloud]] as const) {
    if (used(status) >= PLAN_LIMIT) return `The ${name} plan is running low. I’ll keep it short.`
  }
  return null
}

export function UsageDialog({ metrics, onClose }: { metrics: Metrics | null; onClose: () => void }) {
  const [history, setHistory] = useState<{ down: number; up: number }[]>([])
  const [now, setNow] = useState(() => Date.now())
  const seen = useRef<Metrics | null>(null)
  useEffect(() => {
    if (!metrics || seen.current === metrics) return
    seen.current = metrics
    const { down_mbit: down = 0, up_mbit: up = 0 } = metrics.net ?? {}
    setNow(Date.now())
    setHistory((all) => [...all, { down, up }].slice(-READINGS))
  }, [metrics])

  const said = metrics && remark(metrics)
  return (
    <Modal title="Usage" onClose={onClose}>
      {metrics ? (
        <>
          <div className="plans">
            <Plan name="ChatGPT" status={metrics.chatgpt} now={now} />
            <Plan name="Claude" status={metrics.cloud} now={now} />
          </div>
          <h3>This laptop</h3>
          <div className="tanks">
            <Tank name="CPU" percent={Math.round(metrics.cpu_percent)} note="Processor" />
            <Tank
              name="RAM"
              percent={Math.round((100 * metrics.ram_used_mb) / metrics.ram_total_mb)}
              note={`${gb(metrics.ram_used_mb)} of ${gb(metrics.ram_total_mb)} GB`}
            />
            {metrics.gpu && (
              <Tank
                name="VRAM"
                percent={Math.round((100 * metrics.gpu.vram_used_mb) / metrics.gpu.vram_total_mb)}
                note={`${gb(metrics.gpu.vram_used_mb)} of ${gb(metrics.gpu.vram_total_mb)} GB`}
              />
            )}
            <Tank name="Storage" limit={DISK_LIMIT} percent={Math.round(metrics.disk_percent ?? 0)} note={`${metrics.disk_free_gb ?? 0} GB free`} />
            <Network history={history} />
          </div>
          {said && <p className="remark">{said}</p>}
        </>
      ) : (
        <p>The backend is not connected.</p>
      )}
      <div className="actions">
        <button onClick={onClose}>Close</button>
      </div>
    </Modal>
  )
}
