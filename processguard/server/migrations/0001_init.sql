-- 0001: core tables (DATA_AND_API_CONTRACTS §5.1)
CREATE TABLE analyses (
  id TEXT PRIMARY KEY,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  state TEXT NOT NULL,
  mode TEXT NOT NULL,
  provider TEXT,
  model TEXT,
  text TEXT NOT NULL,
  form_json TEXT,
  review_before_run INTEGER NOT NULL DEFAULT 1,
  confirmed INTEGER NOT NULL DEFAULT 0,
  no_cache INTEGER NOT NULL DEFAULT 0,
  interpreted_json TEXT,
  validator_json TEXT,
  request_json TEXT,
  request_hash TEXT,
  plan_json TEXT,
  outcome_json TEXT,
  claims_sha256 TEXT,
  deterministic_report_md TEXT,
  explanation_json TEXT,
  explain_attempt INTEGER NOT NULL DEFAULT 0,
  verification_json TEXT,
  final_report_md TEXT,
  bundle_sha256 TEXT,
  parent_id TEXT,
  cache_key TEXT,
  idempotency_key TEXT UNIQUE,
  catalog_sha256 TEXT NOT NULL,
  prompt_versions_json TEXT,
  error_json TEXT
);
CREATE INDEX analyses_state ON analyses(state);
CREATE TABLE events (
  analysis_id TEXT NOT NULL REFERENCES analyses(id),
  seq INTEGER NOT NULL,
  ts TEXT NOT NULL,
  type TEXT NOT NULL,
  stage TEXT,
  payload_json TEXT,
  duration_ms REAL,
  PRIMARY KEY (analysis_id, seq)
);
CREATE TABLE tool_results (
  analysis_id TEXT NOT NULL REFERENCES analyses(id),
  result_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  key TEXT NOT NULL,
  tool TEXT NOT NULL,
  args_json TEXT,
  output_json TEXT,
  duration_ms REAL,
  status TEXT NOT NULL,
  PRIMARY KEY (analysis_id, result_id)
);
CREATE TABLE claims (
  analysis_id TEXT NOT NULL REFERENCES analyses(id),
  claim_id TEXT NOT NULL,
  claim_json TEXT NOT NULL,
  PRIMARY KEY (analysis_id, claim_id)
);
CREATE TABLE llm_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  analysis_id TEXT NOT NULL,
  stage TEXT NOT NULL,
  provider TEXT NOT NULL,
  model TEXT NOT NULL,
  prompt_version TEXT,
  prompt_sha256 TEXT,
  input_sha256 TEXT NOT NULL,
  request_text TEXT,
  response_text TEXT,
  input_tokens INTEGER,
  output_tokens INTEGER,
  latency_ms REAL,
  attempt INTEGER,
  status TEXT NOT NULL,
  error_code TEXT,
  ts TEXT NOT NULL
);
CREATE INDEX llm_calls_input ON llm_calls(input_sha256, status);
