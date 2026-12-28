-- "sent_to_cloud" means Anthropic. What one company has seen, the other one has not.
ALTER TABLE messages ADD COLUMN sent_to_openai INTEGER NOT NULL DEFAULT 0;
ALTER TABLE actions ADD COLUMN sent_to_openai INTEGER NOT NULL DEFAULT 0;
