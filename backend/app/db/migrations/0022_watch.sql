-- Watch mode: what the user used and clicked. Only on this laptop, and deleted after some days.
CREATE TABLE activity (
    id    INTEGER PRIMARY KEY AUTOINCREMENT,
    at    TEXT NOT NULL,
    kind  TEXT NOT NULL CHECK (kind IN ('window', 'page', 'click')),
    app   TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',  -- of the window or page, if it may be kept
    site  TEXT NOT NULL DEFAULT '',
    what  TEXT NOT NULL DEFAULT ''   -- the kind and name of the control that was clicked
);
CREATE INDEX activity_at ON activity (at);

-- What the daily review found out: habits, and abilities that are missing. Misunderstandings are in
-- the table lessons.
CREATE TABLE learned (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL CHECK (kind IN ('habit', 'missing')),
    text       TEXT NOT NULL,
    prompt     TEXT NOT NULL DEFAULT '',  -- for Claude Code, if something is missing
    state      TEXT NOT NULL DEFAULT 'waiting' CHECK (state IN ('waiting', 'sent')),
    created_at TEXT NOT NULL
);
