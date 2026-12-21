-- 0004 (public demo mode only, Dec 19): visitors' uploaded simulation results (processguard/upload.py).
-- body is the normalized dataset (validated, canonical JSON); sha256 is its content hash. A dataset is readable only
-- by its owner_hash (the SHA-256 of the uploader's session token) and is deleted after expires_at. client_hash is a
-- hash of the uploader's network address; model spend for the dataset is capped per client_hash per 24 hours.
CREATE TABLE datasets (
  id TEXT PRIMARY KEY,
  owner_hash TEXT NOT NULL,
  client_hash TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  created_at TEXT NOT NULL,
  expires_at REAL NOT NULL,
  size_bytes INTEGER NOT NULL,
  body TEXT NOT NULL
);
CREATE INDEX idx_datasets_owner ON datasets (owner_hash, created_at);
-- the dataset an analysis ran on; NULL = the built-in catalogue
ALTER TABLE analyses ADD COLUMN dataset_id TEXT;
