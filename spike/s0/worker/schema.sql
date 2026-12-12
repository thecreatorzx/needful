CREATE TABLE IF NOT EXISTS blob (
  id TEXT PRIMARY KEY,
  body TEXT NOT NULL,       -- JSON {iv, ct}: ciphertext only
  updated_at INTEGER NOT NULL
);
