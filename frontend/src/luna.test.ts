import { afterEach, expect, test, vi } from 'vitest'
import type { Metrics } from './backend'
import { usageOf } from './luna'

afterEach(() => vi.unstubAllGlobals())

test('shows the fullest part of a plan, and nothing before it is known', () => {
  const service = { enabled: true, allowance: null }
  const metrics = {
    cpu_percent: 12.4, ram_used_mb: 512, ram_total_mb: 1024, gpu: null, disk_percent: 70.2,
    net: { down_mbit: 3.6, up_mbit: 0 }, cloud: service,
    chatgpt: { ...service, allowance: { a: { used_percent: 13, resets_at: 1 }, b: { used_percent: 41.7, resets_at: 1 } } },
  } as unknown as Metrics
  expect(usageOf(metrics)).toEqual({ chatgpt: 42, claude: null, cpu: 12, ram: 50, vram: null, disk: 70, down: 4, up: 0 })
})
