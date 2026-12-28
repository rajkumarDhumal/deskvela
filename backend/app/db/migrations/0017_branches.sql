-- 1 for an action that was copied together with its conversation. The copy tells what the new
-- conversation knows and may do. The log and the search show only the real one.
ALTER TABLE actions ADD COLUMN copied INTEGER NOT NULL DEFAULT 0;
