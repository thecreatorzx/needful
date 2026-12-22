-- Run ONCE (a second run fails with "duplicate column name", which is harmless). The Worker's scheduled job fills old rows.
ALTER TABLE library_item ADD COLUMN title_key TEXT;
CREATE INDEX IF NOT EXISTS ix_library_title_key ON library_item(title_key, publisher);
