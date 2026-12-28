-- What the file tools did, so that it can be undone. Old versions and deleted files are in the
-- Recycle Bin; this only knows where.
CREATE TABLE file_changes (
    id              INTEGER PRIMARY KEY,
    created_at      TEXT NOT NULL,
    question_id     TEXT NOT NULL,  -- the message that led to it
    kind            TEXT NOT NULL,  -- created, replaced, moved or deleted
    path            TEXT NOT NULL,  -- where the file was
    target          TEXT NOT NULL,  -- where it was moved to
    trashed         TEXT NOT NULL,  -- where the Recycle Bin keeps the old one
    made            TEXT NOT NULL,  -- folders created for it, as JSON
    stamp           TEXT NOT NULL,  -- size and time of the new file, to notice later changes
    undone_at       TEXT
);
