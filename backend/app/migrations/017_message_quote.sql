-- A quotation is context, never an answer or approval of an active question.
ALTER TABLE messages ADD COLUMN quoted_message_id TEXT;
