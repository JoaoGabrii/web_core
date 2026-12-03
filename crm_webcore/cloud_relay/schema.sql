CREATE TABLE IF NOT EXISTS incoming_events (
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 body_sha256 TEXT NOT NULL UNIQUE,
 payload TEXT NOT NULL,
 created_at TEXT NOT NULL,
 acknowledged_at TEXT
);
CREATE INDEX IF NOT EXISTS ix_unacked ON incoming_events(acknowledged_at,id);
CREATE TABLE IF NOT EXISTS auto_replies (
 phone TEXT PRIMARY KEY,
 last_at INTEGER NOT NULL
);
