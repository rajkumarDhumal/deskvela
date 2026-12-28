-- Changed instructions. The newest row counts; without a text it means the app's own one. Texts of
-- the user are never replaced by an update, because the app's own ones are only files.
CREATE TABLE prompt_versions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    text       TEXT,
    base       TEXT NOT NULL,  -- a hash of the app's own text at that time
    created_at TEXT NOT NULL
);

CREATE INDEX idx_prompt_versions ON prompt_versions(name, id DESC);

-- Personalities that the user made, or changed from the ones that come with the app.
CREATE TABLE profiles (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    text       TEXT NOT NULL,
    changed_at TEXT NOT NULL
);

-- Fiction, with a memory of its own that never mixes with the one about the user.
CREATE TABLE stories (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    characters TEXT NOT NULL,
    setting    TEXT NOT NULL,
    style      TEXT NOT NULL,
    notes      TEXT NOT NULL,
    changed_at TEXT NOT NULL
);

ALTER TABLE conversations ADD COLUMN story_id TEXT REFERENCES stories(id) ON DELETE CASCADE;
