import type { Task } from './api'

const MARKS = { todo: '○', doing: '…', done: '✓', failed: '✗', skipped: '–' }
const NAMES = { todo: 'open', doing: 'started', done: 'done', failed: 'failed', skipped: 'left out' }

interface Props {
  task: Task
  busy: boolean
  onGoOn: () => void
  onDrop: () => void
}

/** The plan of a longer job, and how far it is. */
export function TaskPlan({ task, busy, onGoOn, onDrop }: Props) {
  const closed = task.steps.filter((s) => s.state !== 'todo' && s.state !== 'doing').length
  const failed = task.steps.filter((s) => s.state === 'failed').length
  const how = failed ? `, ${failed} failed` : ''
  return (
    <section className="task-plan" aria-label="Plan">
      <details>
        <summary>
          <b>{task.goal}</b> <span>{`${closed} of ${task.steps.length} steps${how}`}</span>
        </summary>
        <ol>
          {task.steps.map((step, i) => (
            <li key={i} className={step.state}>
              <span aria-label={NAMES[step.state]}>{MARKS[step.state]}</span>
              <div>
                {step.text}
                {step.note && <small>{step.note}</small>}
              </div>
            </li>
          ))}
        </ol>
      </details>
      {task.state === 'paused' && !busy && (
        <div className="row">
          <button onClick={onGoOn}>Go on</button>
          <button onClick={onDrop}>Drop the plan</button>
        </div>
      )}
    </section>
  )
}
