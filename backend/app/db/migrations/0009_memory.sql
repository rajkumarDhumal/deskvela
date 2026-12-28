-- What the assistant keeps about the user for later conversations, one short sentence each.
CREATE TABLE memories (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    text            TEXT NOT NULL,
    about           TEXT NOT NULL CHECK (about IN ('me', 'people', 'projects', 'decisions', 'other')),
    kind            TEXT NOT NULL CHECK (kind IN ('fact', 'guess', 'temporary')),
    always          INTEGER NOT NULL DEFAULT 0,  -- told to the model in every conversation
    until           TEXT,                        -- a date, only for temporary ones
    created_at      TEXT NOT NULL,
    changed_at      TEXT NOT NULL,
    used_at         TEXT NOT NULL,
    by_user         INTEGER NOT NULL DEFAULT 0,  -- written or corrected by the user in the app
    conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
    sent_to_cloud   INTEGER NOT NULL DEFAULT 0,
    sent_to_openai  INTEGER NOT NULL DEFAULT 0
);
