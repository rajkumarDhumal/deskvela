import { cleanup, render } from '@testing-library/react'
import { afterEach, expect, test } from 'vitest'
import { Markdown } from './Markdown'
import { pickMicrophone } from './voice'

afterEach(cleanup)

test('shows formatting, but no HTML, no pictures and nothing to click', () => {
  const text =
    '**Bold**\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n[docs](https://x.example/a) ![pic](https://x.example/p.png)\n\n' +
    '<img src="https://x.example/q.png"><script>alert(1)</script>'
  const { container } = render(<Markdown text={text} />)
  expect(container.querySelector('strong')?.textContent).toBe('Bold')
  expect(container.querySelectorAll('td')).toHaveLength(2)
  expect(container.querySelector('img, script, a')).toBeNull()
  expect(container.textContent).toContain('docs (https://x.example/a)')
  expect(container.textContent).toContain('[Picture: pic]')
})

test('uses the standard microphone, unless it is the one of headphones', () => {
  const devices = ['Headset (Bluetooth Hands-Free)', 'Microphone Array'].map(
    (label) => ({ label }) as MediaDeviceInfo,
  )
  const headset = 'Headset (Bluetooth Hands-Free)'
  expect(pickMicrophone(devices, '', headset)?.label).toBe('Microphone Array')
  expect(pickMicrophone(devices, '', 'USB microphone')).toBeUndefined()
  expect(pickMicrophone(devices, headset, 'Microphone Array')?.label).toBe(headset)
  expect(pickMicrophone(devices, 'unplugged', 'Microphone Array')).toBeUndefined()
})
