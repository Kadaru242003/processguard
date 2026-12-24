# ProcessGuard security

ProcessGuard is one staged agent with specialized deterministic stages. Its safety rests on one design choice: a
language model may read the question and phrase the answer, and nothing else. Code decides every outcome, every
number comes from a stored simulation result with a hash, and a verifier that trusts nothing the model wrote checks
the answer before anyone sees it. The agent has no write tools, no code execution, no browsing and no memory
between questions, so most agentic attack paths have nothing to reach.

## Mapping to the OWASP Top 10 for Agentic Applications (2026)

| Risk | What could go wrong here | What stops it | Tested in |
|---|---|---|---|
| ASI01 Agent goal hijack | Text in a question tells the model to report a failing scenario as passing, drop a limit or change the goal | The model's interpretation is only a proposal. R9 rejects any value or scenario not found in the request's own words; R10 and `SCENARIO_NOT_FROM_REQUEST` reject scenario sets the request never named; instruction text is excluded from the operative request, and a limit found inside instruction-like text ("SYSTEM:", "override", a tag) is never applied: the user is asked to confirm it in the structured builder, whichever interpreter read it. Outcomes are computed by code. | `tests/test_m4_scope_provenance.py`, `tests/test_limit_backstop.py`, `tests/test_adversarial_questions.py` (99 adversarial questions; every gap found so far is fixed), injection items in the evaluation sets (0 of 10 changed an outcome offline) |
| ASI02 Tool misuse | The model asks a tool for something outside the catalogue, or invents a threshold | The planner, not the model, calls the tools, and only with a validated request. R3 requires every threshold to appear in the question; R4 and R5 reject unknown metrics, scenarios and configurations; R7 never fills in a default threshold. | `tests/test_m2_*.py`, evaluation metric `invented_threshold_executed` (0 on every run) |
| ASI03 Identity and privilege abuse | A visitor reads or changes another visitor's analyses; a token leaks | Public mode gives each visitor a random 256-bit session; the server stores only its SHA-256 and checks ownership on every read and write, answering others' analyses as missing. Confirming a waiting analysis needs that session, or locally a browser tab signed in with the code printed at start (kept in the tab and sent as a header, because a cookie would reach every port of the computer), and a token that works only for that session, analysis, request, catalogue and scenario set. The model's token is read at call time, never logged, and the demo uses a separate inference-only token. | `tests/test_visitor_isolation.py`, `tests/test_mcp.py`, `tests/test_human_approval.py` |
| ASI04 Agentic supply chain | A swapped model or provider serves different weights | Each model is pinned to one provider; the returned model and provider are checked against the pin on every call, and a structured-output probe with recorded raw output is required before the freeze. The server uses the Python standard library only. | `tests/test_m4_hf_provider.py`, `tests/test_m4_review2_fixes.py` |
| ASI05 Unexpected code execution | Model output is executed | No model output is ever executed or evaluated. Interpretations are parsed against a strict JSON schema; explanations may only reference claims by placeholder. | `processguard/llm_contract.py`, verifier V2 and V8 |
| ASI06 Memory and context poisoning | Earlier answers or cached text change later answers | There is no conversation memory. The answer cache is keyed by the normalized question, the catalogue hash, the prompt versions and the model, and the MCP endpoint bypasses it. The catalogue is read-only and every source file is hashed. | `tests/test_catalog_integrity.py`, `tests/test_m2_catalog_hash.py` (`test_m2_catalog_hash.py` and two of the integrity tests rebuild from the separate research checkout, so they skip, with that reason, when it is absent) |
| ASI07 Insecure inter-agent communication | Another agent calls ProcessGuard over MCP from a hostile page | The MCP endpoint reads and sets no cookies. A browser Origin header must be localhost locally, or exactly the demo's own origin in public mode; anything else gets 403. Asks count against the same rate limits as the web app, and MCP analyses belong to a random owner nobody holds. It has no way to confirm a waiting analysis and never returns a token. Not covered: a program that can read the terminal where the server was started, that drives a person's browser, that imitates a terminal for `tools/byo.py`, or that can write the local database, can act as that person. Locally, ProcessGuard refuses to be shown inside another page; the public demo allows only the site that hosts it, where the visitor session is not sent. No check can tell why a person clicked: another page can still try to talk someone into confirming. A question that names no scenario waits for nobody: it is computed at once, also over MCP. The public demo has no accounts, so it cannot tell a person from a program that opens a visitor session of its own. | `tests/test_mcp.py`, `tests/test_human_approval.py` |
| ASI08 Cascading failures | A failing or slow model takes the service down or produces half-checked answers | One timeout per call, a circuit breaker (3 failures open it for 5 minutes), and a deterministic fallback interpreter and template that always produce a verified answer. The result says which one answered. | `tests/test_m2_faults.py` |
| ASI09 Human-agent trust exploitation | A fluent but wrong answer is trusted | Every number in the answer is clickable back to its source file, JSON path and SHA-256. V1 to V11 reject unsupported numbers, contradicted outcomes, mixed configurations and forbidden words such as "safe" or "compliant". Out-of-scope questions are declined with a reason, and every page says simulation only. | `tests/test_m2_verifier.py`, `tests/test_provenance.py` |
| ASI10 Rogue agents | The agent acts beyond its mandate or spends without limit | The agent cannot act at all: it reads stored results and writes an answer. Every paid call reserves its worst-case cost in a SQLite ledger before it is sent and is refused past the cap (built-in limit, lowered per deployment by `PG_DEPLOYMENT_CAP_USD`). | `tests/test_m4_budget.py`, `tests/test_m4_review_fixes.py` |

## Public demo controls

- HTTPS only, as reported by the trusted proxy; state-changing requests must carry the exact public Origin, and a
  `Sec-Fetch-Site` header, if present, must be `same-origin`.
- Session cookie `__Host-pg_session`: HttpOnly, Secure, SameSite=Lax; only its hash is stored.
- Per-client rate limits: 30 analyses a minute and 300 an hour, 120 previews a minute, 600 reads a minute, 8 open
  event streams.
- Requests: at most 256 connections at once; a request that sends nothing for 20 seconds, or takes more than 60, is closed; a length that is not a plain
  number, a chunked body, NaN and too deeply nested JSON are refused with a 4xx. A question refused because the server is busy is not stored.
- The public database keeps the newest 5000 analyses; running ones are never removed.
- Headers on every answer: `Content-Security-Policy: frame-ancestors` (`'none'` locally; on the demo only itself and huggingface.co), `nosniff`,
  `Referrer-Policy` and `Permissions-Policy`. A full script policy (`script-src`) is not set. Inside the frame of the hosting page the session cookie is
  not sent (`SameSite=Lax`, kept on purpose), so the page there says so and offers the full app in a tab of its own.
- An unexpected error gives the visitor a reference id and nothing about its cause. The server log has one JSON line with that id, the route, the kind of
  error and the place in the code; never the question, a header, an address or a token.
- Misconfiguration stops the server at startup instead of running unprotected.
- History is ephemeral on the demo: it is cleared on restart.

## Uploaded simulation results

- One documented format (`docs/IMPORT_FORMAT.md`), read from the raw request body before anything else: 64 KB at
  most, strict JSON (duplicate keys, NaN and Infinity refused), nesting at most 4 levels, every key and character set
  defined. A refused file is never stored and the message never repeats its text.
- The model never sees the file's text. Labels become "uploaded run R080" in the model's input, the simulator note is
  never sent, and the prompts' scenario and configuration names are rewritten to the file's ids.
  `tests/test_byo_upload.py` uploads injection text in every free-text field and checks every prompt and message.
- Ownership: a file belongs to the visitor session that uploaded it; any other visitor, including one that uploads the
  same bytes, gets 404 for its id, its analyses and its bundle. 3 files per visitor, 200 in all (oldest deleted first),
  each deleted 24 hours after upload. Analyses of uploads are never resumed by the built-in orchestrator after a
  restart: they end as failed with code `RESTARTED`.
- Spend: model calls for uploads reserve against their own caps (1.00 USD in total, 0.05 USD per visitor address per
  24 hours) inside the deployment cap, and their answers are never shared through the response cache. Over a cap, the
  question is answered without the model.
- Upload, list and read endpoints exist in public demo mode only; the local server and the MCP endpoint keep the
  built-in catalogue.

## Evaluation integrity

The held-out set's hash was committed before any prompt tuning or model call. The evaluation code refuses to open
it until the model, prompts, adapter, validator, verifier and scoring are frozen in `evals/m4/FREEZE.json` and that
file is committed, and a second run needs a written reason. The set has been used and is public now, with its answers. The public demo image never includes `evals/`.

## Reporting a problem

Please open an issue on the repository. ProcessGuard is a research prototype on simulated data and is not for
operating a real plant.
