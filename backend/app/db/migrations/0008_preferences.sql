-- What the user wants to happen each time a program is opened, or when they say certain words.
CREATE TABLE preferences (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    when_opened INTEGER NOT NULL,
    steps TEXT NOT NULL,
    changed_at TEXT NOT NULL
);
