-- What the user said and what they meant by it, after Luna had understood something else.
CREATE TABLE lessons (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    said       TEXT NOT NULL,
    meant      TEXT NOT NULL,
    before     TEXT NOT NULL,  -- the conversation up to there, as JSON, for tests/understanding
    created_at TEXT NOT NULL
);
