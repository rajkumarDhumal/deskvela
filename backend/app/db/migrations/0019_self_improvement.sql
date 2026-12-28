-- What Luna sent to Claude Code by herself, for the user to read. Kept apart from the actions,
-- because those go away together with their conversation.
CREATE TABLE self_improvement (
    id TEXT PRIMARY KEY,
    sent_at TEXT NOT NULL,
    kind TEXT NOT NULL,
    prompt TEXT NOT NULL,
    replaced TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL CHECK (state IN ('sending', 'arrived', 'unconfirmed', 'not sent'))
);
CREATE INDEX self_improvement_time ON self_improvement (sent_at);
