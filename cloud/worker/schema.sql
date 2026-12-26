-- Ciphertext and public library only. Run once:  wrangler d1 execute needful --remote --file=schema.sql
CREATE TABLE IF NOT EXISTS record (
  ns TEXT NOT NULL, id TEXT NOT NULL, kind TEXT NOT NULL, v INTEGER NOT NULL, updated_at INTEGER NOT NULL,
  iv TEXT NOT NULL, ct TEXT NOT NULL, deleted INTEGER NOT NULL DEFAULT 0, seq INTEGER NOT NULL,
  PRIMARY KEY (ns, id));
CREATE INDEX IF NOT EXISTS ix_record_seq ON record(ns, seq);
CREATE TABLE IF NOT EXISTS meta (ns TEXT PRIMARY KEY, salt TEXT NOT NULL, iterations INTEGER NOT NULL, chk TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS seqno (ns TEXT PRIMARY KEY, n INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS library_item (
  ext_id TEXT PRIMARY KEY, status TEXT NOT NULL, url TEXT, title TEXT, publisher TEXT, published TEXT,
  body TEXT, reasons TEXT, submitted_at INTEGER, seq INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_library_status ON library_item(status, seq);
CREATE INDEX IF NOT EXISTS ix_library_url ON library_item(url);
CREATE INDEX IF NOT EXISTS ix_library_title_pub ON library_item(title, publisher);
CREATE INDEX IF NOT EXISTS ix_library_seq ON library_item(seq);
-- Video and photo posts (media.js). `file` is the media link, `rank` how far it was reviewed (0 = title only).
CREATE TABLE IF NOT EXISTS media_item (
  ext_id TEXT PRIMARY KEY, status TEXT NOT NULL, rank INTEGER NOT NULL, kind TEXT NOT NULL, url TEXT NOT NULL, file TEXT NOT NULL,
  title TEXT NOT NULL, credit TEXT NOT NULL, title_key TEXT NOT NULL, body TEXT NOT NULL, submitted_at INTEGER NOT NULL, seq INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_media_status ON media_item(status, seq);
CREATE INDEX IF NOT EXISTS ix_media_file ON media_item(file);
CREATE INDEX IF NOT EXISTS ix_media_title ON media_item(title_key);
-- Then run each file in migrations/ once, in order.
