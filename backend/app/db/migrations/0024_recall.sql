-- Perfect memory: what was open when. Only on this laptop, and deleted after some days.
CREATE TABLE opened (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    first   TEXT NOT NULL,
    last    TEXT NOT NULL,
    seconds INTEGER NOT NULL DEFAULT 0,  -- how long it was in front
    kind    TEXT NOT NULL CHECK (kind IN ('window', 'page')),
    app     TEXT NOT NULL,
    title   TEXT NOT NULL DEFAULT '',  -- if it may be kept
    site    TEXT NOT NULL DEFAULT '',
    address TEXT NOT NULL DEFAULT '',  -- without what can be private
    whole   INTEGER NOT NULL DEFAULT 1,  -- 0: the address no longer leads to exactly this page
    words   TEXT NOT NULL  -- without their endings, for the search
);
CREATE INDEX opened_last ON opened (last);

CREATE VIRTUAL TABLE opened_words USING fts5(words, content='opened', content_rowid='id', prefix='3');
-- The index only marks what is deleted. recall.py builds it again then, so that nothing stays in it.
CREATE TRIGGER opened_added AFTER INSERT ON opened BEGIN
    INSERT INTO opened_words (rowid, words) VALUES (new.id, new.words);
END;
CREATE TRIGGER opened_deleted AFTER DELETE ON opened BEGIN
    INSERT INTO opened_words (opened_words, rowid, words) VALUES ('delete', old.id, old.words);
END;
