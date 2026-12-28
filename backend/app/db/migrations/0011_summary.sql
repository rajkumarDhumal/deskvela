-- What a long conversation was about before the part that is still sent word for word. Each company
-- has its own, made only from what it had received already.
CREATE TABLE conversation_summaries (
    conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    target          TEXT NOT NULL,
    first           TEXT NOT NULL,  -- the first message that is not covered
    text            TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    PRIMARY KEY (conversation_id, target)
);
