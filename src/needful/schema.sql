-- Needful schema v1. Applied by db.migrate(); every statement is idempotent.
CREATE TABLE IF NOT EXISTS journal (
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, text TEXT NOT NULL,
  saved_at TEXT NOT NULL, extracted_at TEXT, model TEXT, prompt_version TEXT);

CREATE TABLE IF NOT EXISTS day (
  date TEXT PRIMARY KEY, wake TEXT, sleep TEXT, energy INTEGER, mood INTEGER, note TEXT,
  reliability TEXT CHECK (reliability IN ('fresh','stale')),
  phase TEXT CHECK (phase IN ('baseline','picks')),
  journal_id INTEGER REFERENCES journal(id));

CREATE TABLE IF NOT EXISTS tracker_block (
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
  minutes REAL NOT NULL, device TEXT NOT NULL, app TEXT, domain TEXT, aw_category TEXT,
  icatus_division INTEGER, area TEXT, label_source TEXT CHECK (label_source IN ('rule','llm')),
  UNIQUE (device, start, end, app));

CREATE TABLE IF NOT EXISTS label_cache (
  key TEXT PRIMARY KEY, icatus_division INTEGER, area TEXT, source TEXT, created_at TEXT);

CREATE TABLE IF NOT EXISTS episode (
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, start TEXT, end TEXT,
  stated_text TEXT, stated_minutes REAL, minutes REAL, activity TEXT,
  icatus_division INTEGER CHECK (icatus_division BETWEEN 1 AND 9), area TEXT,
  feeling INTEGER CHECK (feeling BETWEEN -2 AND 2), energy INTEGER CHECK (energy BETWEEN 1 AND 5),
  source TEXT CHECK (source IN ('journal','tracker','both')),
  inferred_fields TEXT, evidence_quote TEXT, confidence REAL,
  status TEXT CHECK (status IN ('auto','confirmed','needs_review','rejected')),
  conflict INTEGER DEFAULT 0, journal_id INTEGER REFERENCES journal(id), tracker_block_ids TEXT);
CREATE INDEX IF NOT EXISTS ix_episode_date ON episode(date);

CREATE TABLE IF NOT EXISTS need (
  date TEXT NOT NULL, area TEXT NOT NULL, actual_minutes_7d REAL, target_minutes_7d REAL,
  gap REAL, coverage_days INTEGER, computed_at TEXT, PRIMARY KEY (date, area));

CREATE TABLE IF NOT EXISTS source (
  id INTEGER PRIMARY KEY, name TEXT UNIQUE, kind TEXT, url TEXT, etag TEXT,
  last_modified TEXT, last_fetch TEXT, robots_ok INTEGER);

CREATE TABLE IF NOT EXISTS item (
  id INTEGER PRIMARY KEY, source_id INTEGER REFERENCES source(id), url TEXT UNIQUE, domain TEXT,
  title TEXT, published TEXT, fetched TEXT, text TEXT, content_hash TEXT, area TEXT, type TEXT,
  claims TEXT, time_sensitivity TEXT, summary TEXT, signif_components TEXT, signif REAL,
  duplicate_of INTEGER REFERENCES item(id), status TEXT);

CREATE TABLE IF NOT EXISTS batch (
  id INTEGER PRIMARY KEY, anthropic_batch_id TEXT, kind TEXT, submitted_at TEXT,
  collected_at TEXT, status TEXT, request_count INTEGER, est_cost_usd REAL);

CREATE TABLE IF NOT EXISTS validation (
  id INTEGER PRIMARY KEY, item_id INTEGER REFERENCES item(id), claim_idx INTEGER, claim TEXT,
  verdict TEXT CHECK (verdict IN ('supported','not_supported','not_checkable')),
  quote TEXT, quote_domain TEXT, model TEXT, batch_id INTEGER REFERENCES batch(id),
  factcheck TEXT, created_at TEXT);

CREATE TABLE IF NOT EXISTS triage (
  id INTEGER PRIMARY KEY, item_id INTEGER REFERENCES item(id), label INTEGER, at TEXT);

CREATE TABLE IF NOT EXISTS pick (
  id INTEGER PRIMARY KEY, date TEXT, item_id INTEGER REFERENCES item(id), area TEXT, slot INTEGER,
  prob REAL, reason TEXT, action_if_then TEXT, rank_scores TEXT, shown_at TEXT);

CREATE TABLE IF NOT EXISTS outcome (
  id INTEGER PRIMARY KEY, pick_id INTEGER REFERENCES pick(id), recall_due TEXT, recall_answer TEXT,
  recall_at TEXT, helped TEXT CHECK (helped IN ('helped','meh','no')), helped_at TEXT);

CREATE TABLE IF NOT EXISTS bandit (
  area TEXT PRIMARY KEY, alpha REAL NOT NULL, beta REAL NOT NULL, updated_at TEXT);

CREATE TABLE IF NOT EXISTS egress_log (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, host TEXT NOT NULL, endpoint TEXT, model TEXT,
  purpose TEXT, payload_json TEXT NOT NULL, payload_bytes INTEGER, payload_sha256 TEXT, item_ids TEXT);

CREATE TABLE IF NOT EXISTS fetch_log (
  id INTEGER PRIMARY KEY, ts TEXT NOT NULL, url TEXT, status INTEGER, robots_ok INTEGER, etag_hit INTEGER);

CREATE TABLE IF NOT EXISTS job_state (
  name TEXT PRIMARY KEY, last_success TEXT, last_attempt TEXT, last_error TEXT, max_age_minutes INTEGER);

CREATE TABLE IF NOT EXISTS weekly_rating (
  week TEXT NOT NULL, area TEXT NOT NULL, rating INTEGER CHECK (rating BETWEEN 1 AND 5),
  PRIMARY KEY (week, area));

CREATE TABLE IF NOT EXISTS commitment (
  id INTEGER PRIMARY KEY, journal_id INTEGER REFERENCES journal(id), date TEXT NOT NULL,
  text TEXT NOT NULL, due_date TEXT);

-- Profile (Trip A). Personal values live here, never in shipped files. user_id is one fixed value for now.
CREATE TABLE IF NOT EXISTS profile_area (
  area_id TEXT PRIMARY KEY, user_id TEXT NOT NULL DEFAULT 'owner', label TEXT NOT NULL,
  description TEXT, keywords TEXT, icatus_divisions TEXT, sort INTEGER DEFAULT 0,
  archived INTEGER NOT NULL DEFAULT 0, found_in_data INTEGER NOT NULL DEFAULT 0, updated_at TEXT);

CREATE TABLE IF NOT EXISTS profile_value (
  key TEXT PRIMARY KEY, user_id TEXT NOT NULL DEFAULT 'owner', value TEXT, updated_at TEXT, source TEXT);

CREATE TABLE IF NOT EXISTS profile_anchor (
  id INTEGER PRIMARY KEY, user_id TEXT NOT NULL DEFAULT 'owner', name TEXT NOT NULL, time TEXT, sort INTEGER DEFAULT 0);

CREATE TABLE IF NOT EXISTS profile_topic (
  id INTEGER PRIMARY KEY, user_id TEXT NOT NULL DEFAULT 'owner', name TEXT NOT NULL, rank INTEGER DEFAULT 0);

CREATE TABLE IF NOT EXISTS profile_meta (
  user_id TEXT PRIMARY KEY DEFAULT 'owner', onboarding_state TEXT NOT NULL DEFAULT 'not_started'
    CHECK (onboarding_state IN ('not_started','step','done')),
  step INTEGER NOT NULL DEFAULT 1, updated_at TEXT);

CREATE TABLE IF NOT EXISTS do_feedback (
  id INTEGER PRIMARY KEY, user_id TEXT NOT NULL DEFAULT 'owner', date TEXT NOT NULL, area TEXT,
  action_key TEXT, answer TEXT CHECK (answer IN ('done','not_now','not_relevant')), at TEXT);

-- Learn L3/L4: slides and quiz questions belong to the ITEM (public content, shared); a post is a `pick` row.
CREATE TABLE IF NOT EXISTS item_digest (
  item_id INTEGER PRIMARY KEY REFERENCES item(id), status TEXT, attempts INTEGER NOT NULL DEFAULT 0,
  model TEXT, error TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS item_slide (
  item_id INTEGER NOT NULL REFERENCES item(id), idx INTEGER NOT NULL, type TEXT NOT NULL, payload TEXT NOT NULL,
  PRIMARY KEY (item_id, idx));
CREATE TABLE IF NOT EXISTS item_trust (
  item_id INTEGER PRIMARY KEY REFERENCES item(id), signals TEXT NOT NULL);   -- the cloud's verified checks for the reliability score
CREATE TABLE IF NOT EXISTS item_claim (   -- claims the routine saw in the article (the cloud checked each figure is in the text); status is filled by the laptop's checker
  item_id INTEGER NOT NULL REFERENCES item(id), idx INTEGER NOT NULL, claim TEXT NOT NULL, figure TEXT NOT NULL, cited_url TEXT,
  status TEXT NOT NULL DEFAULT 'unchecked', checked_at TEXT, evidence TEXT, tries INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (item_id, idx));
CREATE TABLE IF NOT EXISTS quiz_question (
  id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES item(id), q TEXT NOT NULL, options TEXT NOT NULL,
  correct INTEGER NOT NULL, explanation TEXT, key_phrase TEXT, status TEXT NOT NULL DEFAULT 'active');
CREATE TABLE IF NOT EXISTS quiz_answer (
  id INTEGER PRIMARY KEY, question_id INTEGER NOT NULL REFERENCES quiz_question(id),
  pick_id INTEGER REFERENCES pick(id), chosen INTEGER NOT NULL, correct INTEGER NOT NULL, at TEXT);
CREATE TABLE IF NOT EXISTS learn_state (
  pick_id INTEGER PRIMARY KEY REFERENCES pick(id), state TEXT NOT NULL CHECK (state IN ('done','skipped')), at TEXT);

CREATE TABLE IF NOT EXISTS sync_cursor (name TEXT PRIMARY KEY, cursor INTEGER NOT NULL DEFAULT 0, updated_at TEXT);

-- Cloud worker (Trip B): commands already run, and the last pushed state of each snapshot (so unchanged ones are not re-sent).
CREATE TABLE IF NOT EXISTS command_log (id TEXT PRIMARY KEY, type TEXT, status TEXT, code TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS tracker_day_read (date TEXT PRIMARY KEY, read_at TEXT NOT NULL, ingest_version TEXT);   -- when each day was last read from ActivityWatch
CREATE TABLE IF NOT EXISTS app_kv (name TEXT PRIMARY KEY, value TEXT NOT NULL, at TEXT);   -- small app facts, e.g. the last system check the phone asked for
CREATE TABLE IF NOT EXISTS snapshot_state (id TEXT PRIMARY KEY, sha TEXT NOT NULL, at TEXT);

-- M9/M10 (2026-12-16). Which sources and areas helped (Thompson sampling inside a Learn slot), and spaced recall of cards already read.
CREATE TABLE IF NOT EXISTS learn_bandit (
  kind TEXT NOT NULL CHECK (kind IN ('source','area')), key TEXT NOT NULL, alpha REAL NOT NULL, beta REAL NOT NULL, updated_at TEXT,
  PRIMARY KEY (kind, key));
CREATE TABLE IF NOT EXISTS recall (
  id INTEGER PRIMARY KEY, pick_id INTEGER NOT NULL REFERENCES pick(id), step INTEGER NOT NULL, due TEXT NOT NULL,
  question_id INTEGER REFERENCES quiz_question(id), correct INTEGER, answered_at TEXT, UNIQUE (pick_id, step));
-- Learn reserve: cards already ranked and picked for today but not yet shown. The phone reveals them with Load more even when the laptop is off.
CREATE TABLE IF NOT EXISTS pick_reserve (pick_id INTEGER PRIMARY KEY REFERENCES pick(id));
