import type { Metrics } from './backend'

const gb = (mb: number) => (mb / 1024).toFixed(1)

export function StatusBar(props: { connected: boolean; metrics: Metrics | null; onOpen: () => void }) {
  const { connected, metrics, onOpen } = props
  return (
    <footer className="status-bar">
      <span className={connected ? 'dot ok' : 'dot'} aria-hidden="true" />
      <span role="status">{connected ? 'Backend connected' : 'Backend not connected'}</span>
      {metrics && (
        <ul aria-label="Resource usage">
          <li>CPU {Math.round(metrics.cpu_percent)}%</li>
          <li>
            RAM {gb(metrics.ram_used_mb)} / {gb(metrics.ram_total_mb)} GB
          </li>
          {metrics.gpu ? (
            <>
              <li>GPU {metrics.gpu.percent}%</li>
              <li>
                VRAM {gb(metrics.gpu.vram_used_mb)} / {gb(metrics.gpu.vram_total_mb)} GB
              </li>
            </>
          ) : (
            <li>GPU not available</li>
          )}
        </ul>
      )}
      {metrics && <button onClick={onOpen}>Usage</button>}
    </footer>
  )
}
