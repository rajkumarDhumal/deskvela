-- The night shift: a list that Claude Code works through while the user sleeps.
CREATE TABLE night_items (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    text     TEXT NOT NULL,
    folder   TEXT NOT NULL,               -- of the project
    state    TEXT NOT NULL DEFAULT 'waiting'
             CHECK (state IN ('waiting', 'working', 'done', 'needs you', 'failed')),
    session  TEXT NOT NULL DEFAULT '',    -- of Claude Code, to go on after a pause
    base     TEXT NOT NULL DEFAULT '',    -- the commit before this item
    note     TEXT NOT NULL DEFAULT '',    -- what came of it
    asks     TEXT NOT NULL DEFAULT '',    -- what needs the user
    tests    TEXT NOT NULL DEFAULT '',
    ended_at TEXT NOT NULL DEFAULT ''
);
