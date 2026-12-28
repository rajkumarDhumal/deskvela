-- Everything the assistant did or tried to do on this computer. Rows outlive their conversation,
-- but their contents are cleared when it is deleted.
CREATE TABLE actions (
    id              TEXT PRIMARY KEY,
    conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL,
    question_id     TEXT REFERENCES messages(id) ON DELETE SET NULL,
    created_at      TEXT NOT NULL,
    finished_at     TEXT,
    tool            TEXT NOT NULL,
    arguments       TEXT NOT NULL,
    summary         TEXT NOT NULL,
    state           TEXT NOT NULL CHECK (state IN
        ('waiting', 'running', 'done', 'failed', 'declined', 'stopped', 'interrupted')),
    approved        INTEGER NOT NULL DEFAULT 0,
    result          TEXT NOT NULL DEFAULT '',
    sent_to_cloud   INTEGER NOT NULL DEFAULT 0
);

CREATE INDEX idx_actions_question ON actions(question_id);
CREATE INDEX idx_actions_created ON actions(created_at DESC);
