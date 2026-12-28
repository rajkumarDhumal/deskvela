import { invoke, isTauri } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import { useEffect, useState } from 'react'
import type { ChatGptStatus, CloudStatus, Reminder } from './api'
import type { Developer } from './board'

/** Reported by the desktop shell, which starts and owns the backend process. */
export type ShellStatus =
  | { state: 'starting' }
  | { state: 'ready'; url: string; token: string }
  | { state: 'failed'; message: string }

export interface Watching {
  state: 'on' | 'paused' | 'showing'
  until: string | null
  only_memory?: boolean // perfect memory without watch mode
}

export interface SpeaksUpNotice {
  key: string
  say: string
  state: 'waiting' | 'done' // waiting: the user has to do something
}

export interface Metrics {
  cpu_percent: number
  ram_used_mb: number
  ram_total_mb: number
  gpu: { percent: number; vram_used_mb: number; vram_total_mb: number } | null
  permission?: boolean // Windows asks the user whether a program may change the system
  /** What she tells by herself now, until the interface says that it did. */
  speaks_up?: SpeaksUpNotice | null
  check?: number | null // Claude Code stopped while she watches it
  reminders?: Reminder[] // that are due
  /** What the day holds, until the user closes it. */
  morning?: { key: string; say: string; lines: string[] } | null
  /** While watch mode or perfect memory is on or paused, for the sign on the screen. */
  watching?: Watching | null
  /** Something the app did by itself, shown for a moment. */
  notice?: { id: number; text: string } | null
  /** Only while Developer mode is on. */
  developer?: Developer | null
  disk_percent?: number
  disk_free_gb?: number
  net?: { down_mbit: number; up_mbit: number }
  cloud: CloudStatus
  chatgpt: ChatGptStatus
}

const RECONNECT_MS = 1500

function browserStatus(): ShellStatus {
  const url: unknown = import.meta.env.VITE_BACKEND_URL
  const token: unknown = import.meta.env.VITE_BACKEND_TOKEN
  if (typeof url === 'string' && typeof token === 'string') return { state: 'ready', url, token }
  return { state: 'failed', message: 'Open the desktop app, or start development with tools/dev.ps1.' }
}

export function useShellStatus(): ShellStatus {
  const [status, setStatus] = useState<ShellStatus>(() =>
    isTauri() ? { state: 'starting' } : browserStatus(),
  )
  useEffect(() => {
    if (!isTauri()) return
    let active = true
    const update = (next: ShellStatus) => {
      if (active) setStatus(next)
    }
    // Subscribe first, then read the current value, so no change is missed in between.
    const unlisten = listen<ShellStatus>('backend-status', (event) => update(event.payload))
    unlisten
      .then(() => invoke<ShellStatus>('backend_status'))
      .then(update)
      .catch((error: unknown) => update({ state: 'failed', message: String(error) }))
    return () => {
      active = false
      void unlisten.then((stop) => stop())
    }
  }, [])
  return status
}

/** Calls back when the user presses the shortcut for talking, also while another program is in front. */
export function onTalkShortcut(talk: () => void): () => void {
  if (!isTauri()) return () => {}
  const unlisten = listen('talk', talk)
  return () => void unlisten.then((stop) => stop())
}

/** Calls back when the user closed the main window, which only hides it. */
export function onHidden(hidden: () => void): () => void {
  if (!isTauri()) return () => {}
  const unlisten = listen('window-hidden', hidden)
  return () => void unlisten.then((stop) => stop())
}

/** Ends the whole app. */
export function quitApp(): void {
  if (isTauri()) void invoke('quit')
}

/** Whether Windows starts the app after signing in. Null in a browser, where nobody knows. */
export async function startsWithWindows(): Promise<boolean | null> {
  return isTauri() ? invoke<boolean>('starts_with_windows') : null
}

/** Returns what is true afterwards. */
export async function setStartsWithWindows(on: boolean): Promise<boolean | null> {
  return isTauri() ? invoke<boolean>('start_with_windows', { on }) : null
}

/** Shows or hides Luna's own window, which lies over all others. */
export function showLuna(on: boolean): void {
  if (isTauri()) void invoke('overlay_show', { on })
}

/** The chat window of this app. Hidden, it can be opened from the icon near the clock. */
export function showMain(on: boolean): void {
  if (isTauri()) void invoke(on ? 'show_main' : 'hide_main')
}

/** Closes the whole app and starts it again. */
export function restartApp(): void {
  if (isTauri()) void invoke('restart_app')
  else location.reload()
}

export function restartBackend(): void {
  if (isTauri()) void invoke('restart_backend')
  else location.reload()
}

/** Live event stream. Metrics are cleared when the connection drops, so they are never stale. */
export function useEvents(status: ShellStatus): { connected: boolean; metrics: Metrics | null } {
  const [connected, setConnected] = useState(false)
  const [metrics, setMetrics] = useState<Metrics | null>(null)
  const url = status.state === 'ready' ? status.url : null
  const token = status.state === 'ready' ? status.token : null

  useEffect(() => {
    if (!url || !token) return
    let socket: WebSocket
    let retry: ReturnType<typeof setTimeout> | undefined
    let stopped = false

    const connect = () => {
      socket = new WebSocket(`${url.replace(/^http/, 'ws')}/events`)
      socket.onopen = () => socket.send(JSON.stringify({ token }))
      socket.onmessage = (message) => {
        if (stopped) return
        const event = JSON.parse(String(message.data)) as { type: string }
        if (event.type === 'ready') setConnected(true)
        else if (event.type === 'metrics') setMetrics(event as unknown as Metrics)
      }
      socket.onclose = () => {
        if (stopped) return
        setConnected(false)
        setMetrics(null)
        retry = setTimeout(connect, RECONNECT_MS)
      }
    }
    connect()
    return () => {
      stopped = true
      clearTimeout(retry)
      socket.close()
      setConnected(false)
      setMetrics(null)
    }
  }, [url, token])

  return { connected, metrics }
}
