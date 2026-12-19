-- 0003 (public demo mode only): anonymous visitor ownership. Applied only when PG_PUBLIC_DEMO=1.
-- owner_hash is the SHA-256 of the visitor's session token (the token itself is never stored).
-- NULL owner_hash = no visitor owns it: never readable in public mode unless public_example = 1.
-- public_example = 1 is set only by the server's own example seeding, never through the API.
ALTER TABLE analyses ADD COLUMN owner_hash TEXT;
ALTER TABLE analyses ADD COLUMN public_example INTEGER NOT NULL DEFAULT 0;
CREATE INDEX idx_analyses_owner ON analyses (owner_hash, created_at);
CREATE TABLE visitor_sessions (
  token_hash TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  expires_at REAL NOT NULL
);
