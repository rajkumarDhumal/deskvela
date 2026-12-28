-- 1 if the user did not want the result to be sent to Claude. "sent_to_cloud" stays set, because
-- Claude knows the request itself.
ALTER TABLE actions ADD COLUMN withheld INTEGER NOT NULL DEFAULT 0;
