-- What the user wants to be reminded of. `at` is when it was meant for. `shows_at` is when it is
-- told: the same, or later if the user put it off. All times are UTC.
CREATE TABLE reminders (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    text       TEXT NOT NULL,
    at         TEXT NOT NULL,
    shows_at   TEXT NOT NULL,
    repeats    TEXT NOT NULL CHECK (repeats IN ('once', 'daily', 'weekdays', 'weekly')),
    due        INTEGER NOT NULL DEFAULT 0,  -- 1 from when it is told until the user closes it
    created_at TEXT NOT NULL
);
