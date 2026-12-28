-- Pictures that the user put into a message. The interface has made them smaller already.
CREATE TABLE pictures (
    id         TEXT PRIMARY KEY,
    message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    position   INTEGER NOT NULL,
    type       TEXT NOT NULL,
    data       BLOB NOT NULL
);

CREATE INDEX idx_pictures ON pictures(message_id, position);
