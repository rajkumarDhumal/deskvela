-- Jobs with several steps, so that they can go on after an error, a stop or a restart.
CREATE TABLE tasks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    goal            TEXT NOT NULL,
    steps           TEXT NOT NULL,  -- JSON: [{"text", "state", "note"}]
    state           TEXT NOT NULL CHECK (state IN ('active', 'paused', 'done', 'dropped')),
    created_at      TEXT NOT NULL,
    changed_at      TEXT NOT NULL
);

CREATE INDEX idx_tasks_conversation ON tasks(conversation_id, id DESC);
