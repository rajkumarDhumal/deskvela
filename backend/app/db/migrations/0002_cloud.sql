ALTER TABLE messages ADD COLUMN provider TEXT;
UPDATE messages SET provider = 'local' WHERE role = 'assistant';

-- 1 once the text has left this laptop. Decides when approval is needed.
ALTER TABLE messages ADD COLUMN sent_to_cloud INTEGER NOT NULL DEFAULT 0;

CREATE TABLE cloud_usage (
    id                 INTEGER PRIMARY KEY,
    created_at         TEXT NOT NULL,
    provider           TEXT NOT NULL,
    model              TEXT NOT NULL,
    input_tokens       INTEGER NOT NULL,
    output_tokens      INTEGER NOT NULL,
    api_equivalent_usd REAL
);
