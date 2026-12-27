"""Shared DDL for migrations and empty-database bootstrap, not application writes."""
RICH_PAIR_CHECK = """(
    (content_format = 'markdown-v1' AND rich_content_encrypted IS NULL)
    OR
    (content_format = 'rich-v1' AND rich_content_encrypted IS NOT NULL
     AND length(rich_content_encrypted) BETWEEN 44 AND 262188
     AND left(rich_content_encrypted, 4) = 'rv1:')
)"""

RICH_WRITE_FUNCTION = """
CREATE FUNCTION guard_rich_message_write() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.content_format = 'rich-v1' THEN
        IF NEW.content_format <> 'rich-v1'
            OR NEW.id IS DISTINCT FROM OLD.id
            OR NEW.chat_id IS DISTINCT FROM OLD.chat_id
            OR NEW.sender_id IS DISTINCT FROM OLD.sender_id
            OR ((NEW.content_encrypted IS DISTINCT FROM OLD.content_encrypted)
                <> (NEW.rich_content_encrypted IS DISTINCT FROM OLD.rich_content_encrypted)) THEN
            RAISE EXCEPTION 'Invalid rich message update' USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$
"""

RICH_WRITE_TRIGGER = """
CREATE TRIGGER guard_rich_message_write
BEFORE UPDATE ON chat_messages
FOR EACH ROW EXECUTE FUNCTION guard_rich_message_write()
"""
