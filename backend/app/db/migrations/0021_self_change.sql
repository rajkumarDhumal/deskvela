-- The commit this app was at before the prompt went out, so that what came of it can be undone.
ALTER TABLE self_improvement ADD COLUMN head TEXT NOT NULL DEFAULT '';
