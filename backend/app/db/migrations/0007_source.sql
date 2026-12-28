-- The private websites that the result came from, one per line. Files, commands and programs are
-- recognised by their tool.
ALTER TABLE actions ADD COLUMN source TEXT NOT NULL DEFAULT '';
