ALTER TABLE messages ADD COLUMN quoted_message_id TEXT;
ALTER TABLE user_feedback ADD COLUMN message_context_json TEXT;
