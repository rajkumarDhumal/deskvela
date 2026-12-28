import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, test, vi } from 'vitest'
import type { Task } from './api'
import { TaskPlan } from './TaskPlan'

afterEach(cleanup)

const task: Task = {
  id: 1, conversation_id: 'c', goal: 'Tidy the reports', state: 'paused',
  steps: [
    { text: 'Find them', state: 'done', note: 'saw 3 files' },
    { text: 'Rename them', state: 'failed', note: 'one is open in Word' },
    { text: 'Sort them', state: 'todo', note: '' },
  ],
}

test('shows how far a job is, and goes on or drops it', () => {
  const [goOn, drop] = [vi.fn(), vi.fn()]
  render(<TaskPlan task={task} busy={false} onGoOn={goOn} onDrop={drop} />)
  expect(screen.getByText('2 of 3 steps, 1 failed')).toBeTruthy()
  expect(screen.getByText('one is open in Word')).toBeTruthy()
  fireEvent.click(screen.getByText('Go on'))
  fireEvent.click(screen.getByText('Drop the plan'))
  expect([goOn, drop].map((f) => f.mock.calls.length)).toEqual([1, 1])
})

test('offers nothing while it works or when it is finished', () => {
  const { rerender } = render(<TaskPlan task={task} busy onGoOn={vi.fn()} onDrop={vi.fn()} />)
  expect(screen.queryByText('Go on')).toBeNull()
  rerender(<TaskPlan task={{ ...task, state: 'done' }} busy={false} onGoOn={vi.fn()} onDrop={vi.fn()} />)
  expect(screen.queryByText('Go on')).toBeNull()
})
