import type { Level } from './api'

const LEVELS: [Level, string, string][] = [
  ['look', 'Look only', 'She reads and answers, and changes nothing.'],
  [
    'everyday',
    'Everyday',
    'She opens programs, clicks and types. She asks before files change, before commands, and before anything with consequences.',
  ],
  [
    'full',
    'Full',
    'She also changes files and runs commands at once, in all your personal folders, and can use the Claude app. She asks only before what is important or cannot be undone. A misheard sentence or a trick text can do more harm here.',
  ],
]

/** What the assistant may do. Only the user can raise it, and only here. */
export function LevelChoice(props: {
  level: Level
  disabled?: boolean
  onChange: (level: Level) => void
}) {
  return (
    <fieldset className="levels" disabled={props.disabled}>
      <legend>Access level</legend>
      {LEVELS.map(([level, name, about]) => (
        <label key={level}>
          <input
            type="radio"
            name="level"
            checked={props.level === level}
            onChange={() => props.onChange(level)}
          />
          <span>
            <strong>{name}</strong> {about}
          </span>
        </label>
      ))}
      <p>
        She always asks before deleting, sending, installing, shutting down or closing unsaved work, and before a
        message goes to Claude Code. She tells such steps by their wording, so an unusual one can slip through.
        Passwords, payments and games are always left to you. By voice you can only lower the level.
      </p>
    </fieldset>
  )
}
