-- What the user said when a question was answered by voice.
ALTER TABLE actions ADD COLUMN spoken TEXT NOT NULL DEFAULT '';
