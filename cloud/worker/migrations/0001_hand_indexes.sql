-- Indexes first added by hand on the live database. Safe to repeat.
CREATE INDEX IF NOT EXISTS ix_library_url ON library_item(url);
CREATE INDEX IF NOT EXISTS ix_library_title_pub ON library_item(title, publisher);
CREATE INDEX IF NOT EXISTS ix_library_seq ON library_item(seq);
