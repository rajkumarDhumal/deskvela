import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, test } from 'vitest'
import type { Metrics } from './backend'
import { UsageDialog } from './Usage'

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true
  }
})
afterEach(cleanup)

const metrics = (vram: number) => ({
  cpu_percent: 30, ram_used_mb: 8192, ram_total_mb: 24576, disk_percent: 74, disk_free_gb: 133,
  gpu: { percent: 1, vram_used_mb: vram, vram_total_mb: 4096 }, net: { down_mbit: 24, up_mbit: 3 },
  cloud: { enabled: true, allowance: { five_hour: { used_percent: 81, resets_at: null } } },
  chatgpt: { enabled: true, allowance: null },
}) as unknown as Metrics

test('shows plans and laptop', () => {
  render(<UsageDialog metrics={metrics(1024)} onClose={() => undefined} />)
  expect(screen.getByText('81% · High')).toBeTruthy()
  expect(screen.getByText('Known after ChatGPT has answered once.')).toBeTruthy()
  expect(screen.getByText('8.0 of 24.0 GB')).toBeTruthy()
  expect(screen.getByText(/Claude plan is running low/)).toBeTruthy()
})

test('says something about graphics memory only when it is nearly full', () => {
  render(<UsageDialog metrics={metrics(4000)} onClose={() => undefined} />)
  expect(screen.getByText(/graphics memory is nearly full/)).toBeTruthy()
  expect(screen.getByText('3.9 of 4.0 GB · Nearly full')).toBeTruthy()
})
