// Typed client for the ProcessGuard REST API and SSE event stream.
// Rule: the UI never formats or rounds result numbers. Every displayed value is a backend `rendered` string,
// and every PASS/FAIL label is the backend verdict computed from unrounded values.

import { FRAMED } from './frame'

export type State =
  | 'RECEIVED' | 'INTERPRETING' | 'VALIDATED' | 'EXECUTING_TOOLS' | 'OUTCOME_DECIDED' | 'EXPLAINING'
  | 'VERIFYING' | 'REPAIRING' | 'AWAITING_CLARIFICATION' | 'COMPLETED' | 'COMPLETED_FALLBACK'
  | 'REJECTED_UNSUPPORTED' | 'FAILED'

export const TERMINAL: State[] = ['COMPLETED', 'COMPLETED_FALLBACK', 'REJECTED_UNSUPPORTED', 'FAILED']

export type OutcomeClass = 'NOT_ANSWERABLE' | 'INFEASIBLE' | 'FEASIBLE_UNIQUE' | 'FEASIBLE_BEST' | 'FEASIBLE_TIE'
  | 'FEASIBLE_NO_OBJECTIVE' | 'COMPARISON_ONLY'

export interface Constraint { metric: string; operator: string; value: number; source_span?: string; origin?: string; unit?: string }
export interface Clarification {
  field: string; question: string; options: string[]; source_span?: string
  pending?: { kind: string; operator?: string; value?: number; metric?: string }
  failures?: { code: string; message: string }[]
}
export interface Unsupported { code: string; source_span: string; explanation: string }
export interface Interpreted {
  objective: { metric: string; direction: string; source_span: string; origin?: string } | null
  constraints: Constraint[]; scenario_ids: string[] | null; config_id: string | null; priority_order: string[] | null
  clarifications: Clarification[]; unsupported: Unsupported[]; assumptions: string[]; interpretation_notes: string
  comparison_requested: boolean
  selection_origin?: Record<string, string>
  clause_ledger?: OpenClause[]
}
/** One part of the question that was not read cleanly. Written by the server only; it never leaves the list. */
export interface OpenClause {
  id: string; kind: string; text: string; question: string; status: 'open' | 'settled' | 'excluded'; how: string
  /** A concentration limit that names no statistic: the stored summaries to choose from, and the limit as written. */
  limit?: { options: string[]; operator: string; value: number; unit: string }
}
export interface ClauseNote { text: string; status: 'settled' | 'excluded' | 'unused'; how: string; detail: string }
export interface Check { rule: string; status: string; failures: unknown[] | number }
export interface RequestDict {
  constraints: { metric: string; operator: string; value: number }[]
  objective: { metric: string; direction: string } | null
  scenario_ids: string[]; config_id: string; priority_order: string[]; unsupported: Unsupported[]
  config_origin?: string
  /** Parts of the question settled or left out by the user (absent when the question was read as written). */
  clauses?: ClauseNote[]
}
export interface Flag { code: string; scenario_id: string; constraint_index?: number }
export interface Outcome {
  cls: OutcomeClass; headline: string; feasible_set: string[]; best: string | null; tied: string[]
  closest_under_priority: string | null; flags: Flag[]
  /** M4 review 3: a comparison request with an objective ranks only the scenarios in the request. */
  comparison?: BoundedComparison | null
}
export interface BoundedComparison {
  scope: 'bounded_comparison'; global_optimum: false; metric: string; scenarios: string[]; better: 'lower' | 'higher'
  status: 'WINNER' | 'TIE' | 'MISSING_VALUE' | 'INVALID_SCOPE'; winner: string | null; runner_up: string | null
  tied: string[]; missing: string[]; rendered_values?: Record<string, string>; rendered_difference?: string
  claim_refs?: { values: Record<string, string>; ranking: string | null; outcome: string; difference: string | null }
}
/** The scenario set to confirm before anything runs. Worked out by the server; `token` belongs to this browser session and to
 *  this exact set and request. It is null for a browser that is not signed in. */
export interface ScenarioScope {
  status: 'clear' | 'chosen' | 'unresolved'; included: string[]; excluded: string[]; unresolved: string[]
  available: string[]; text: string; token: string | null
  /** The limits and the goal as they will be computed, in words */
  reading: string
}
export interface Summary {
  id: string; created_at: string; updated_at: string; state: State; mode: string; provider: string; model: string
  scenario_scope?: ScenarioScope | null
  confirm_token?: string | null; sign_in_required?: boolean
  review_before_run: boolean; confirmed: boolean; interpreted: Interpreted | null; clarifications: Clarification[]
  validator: { status: string; checks: Check[] } | null; request: RequestDict | null; outcome: Outcome | null
  verification: { status: string; attempt: number; codes: string[]; checks: Check[]; placeholders_checked: number; assertions_checked: number } | null
  error: { code: string; message: string } | null; catalog_sha256: string; bundle_sha256: string | null
  text: string; form: unknown; explain_attempt: number; test_label: string | null
  model_usage?: Record<'interpret' | 'explain', StageModelUsage>
  usage?: AnalysisUsage
  /** Set when the analysis ran on the visitor's own uploaded simulation results (public demo only). */
  dataset?: { id: string; sha256: string; uploaded: true; simulation_only: true }
}
/** One visitor's uploaded dataset (POST /api/datasets). Owner-only; deleted 24 hours after upload. */
export interface DatasetInfo {
  id: string; sha256: string; created_at: string; size_bytes: number; format: string
  scenarios: { id: string; label: string }[]; configs: string[]; metrics: string[]
  limits_basis: 'bsm2' | 'declared'; effluent_limits_g_m3: Record<string, number>; simulation_only: true; notice: string; expires_at: number
}
export interface UploadRejected { error: 'UPLOAD_REJECTED'; code: string; message: string }
/** Paid model calls for one analysis, priced at the pinned model's catalogue price. Mock and fallback work cost nothing. */
export interface AnalysisUsage { model_calls: number; accepted_calls?: number; rejected_calls?: number; failed_calls?: number; unsent_calls?: number; retries?: number; cached_replies?: number; cost_known?: boolean; cost_unknown_calls?: number; input_tokens: number; output_tokens: number; model_latency_ms: number; cost_usd: number; rendered_cost: string; rendered_tokens: string }
export type ModelSource = 'real_model' | 'real_model_unverified' | 'mock' | 'deterministic_fallback' | 'not_called'
export interface StageModelUsage { source: ModelSource; provider: string | null; model: string | null; fallback_reason: string | null; calls_ok?: number; failure_codes?: string[] }
export interface PerConfigDisplay { observed: string; threshold: string; margin: string; operator: string; verdict: 'PASS' | 'FAIL'; precision_raised: boolean }
export interface Claim {
  claim_id: string; type: string; value: unknown; rendered: string; config_id: string; routing: string
  timestep_min: number; source_file: string; source_sha256: string; json_paths: string[]; run_ids: string[]
  run_artifact_sha256s: string[]; hash_recorded: string[]
  evaluation_window: { start_d: number; end_d: number; span_d: number; span_d_by_run?: Record<string, number> }
  sensitivity: {
    result_stability?: string; robustness?: string; robustness_decision?: string
    per_config_values?: Record<string, number>; per_config_pass?: Record<string, boolean>
    per_config_display?: Record<string, PerConfigDisplay>
  }
  result_ref: string; scenario_id: string | null; metric_id: string | null; unit: string | null
  display_decimals: number | null
  constraint: {
    index: number; operator: string; threshold: number; pass: boolean; verdict: 'PASS' | 'FAIL'
    near_threshold: boolean; precision_raised: boolean; rendered_threshold: string; rendered_exceedance: string
    rendered_margin: string
  } | null
  derived_from: { formula: string; inputs: string[] } | null
  detail: Record<string, unknown>
}
export type Part = { t: 'text'; v: string } | { t: 'outcome'; v: string } | { t: 'claim'; id: string; field: string | null; v: string }
export interface TokenSection { id: string; title: string; segments: { parts: Part[]; claim_refs: string[] }[] }
export interface Report extends Summary {
  claims: Claim[]; explanation_tokens: TokenSection[] | null; explanation_parts?: { kept: string[]; sections: TokenSection[]; note?: string | null; provenance?: { generated: number } | null } | null; deterministic_report_md: string; final_report_md: string
}
export interface PgEvent { seq: number; ts: string; type: string; stage: string | null; payload: Record<string, unknown>; duration_ms: number | null }
export interface CatalogInfo {
  scenarios: { id: string; label: string; kla: number[] }[]
  configs: { id: string; results_key: string; routing: string; timestep_min: number; role: string }[]
  metrics: { id: string; label: string; unit: string }[]
  content_sha256: string
  evaluation_window: Record<string, unknown>
  limitations: { id?: string; text?: string }[] | unknown[]
}
export interface Health {
  status: string; catalog: { content_sha256: string; verified: boolean; version: string }
  model_mode: string; provider: string; model?: string | null
  circuit_breaker?: { open: boolean }
  persistence: { mode: 'durable' | 'ephemeral'; reasons: string[]; data_dir: string | null; boots: number }
  journal_mode: string; test_label: string | null
  public_demo?: boolean
}
export interface Preview { interpreted: Interpreted; validator: { status: string; checks: Check[]; clarifications: Clarification[] }; request: RequestDict | null; scenario_scope?: Omit<ScenarioScope, 'token'> | null }

/** The 21-level aeration sweep. The pipeline never reads it; each analysis screens its limits against it (processguard/sweep.py). */
export interface SweepRow {
  level_id: string; level: number; rendered_level: string; stored_scenario: string | null
  values: Record<string, number>; rendered: Record<string, string>; timestep_oci_change: string | null
}
export type Sweep =
  | { status: 'ready'; levels: number; levels_15min: number; columns: { id: string; label: string; unit: string }[]
      rows: SweepRow[]; sha256: string; used_for_answers: false; screened_per_analysis?: boolean; note: string }
  | { status: 'not_ready' | 'unavailable'; used_for_answers: false; message: string }

/** One analysis's limits and goal screened, in code, against the 21-level sweep (GET /api/analyses/<id>/sweep). */
export interface ScreenCheck { constraint_index: number; metric: string; pass: boolean; observed: string; threshold: string; margin: string; verdict: 'PASS' | 'FAIL' }
export interface ScreenRow {
  level_id: string; level: number; rendered_level: string; stored_scenario: string | null
  values: Record<string, number>; rendered: Record<string, string>; json_paths: Record<string, string[]>
  checks: ScreenCheck[]; meets_all: boolean | null
}
export type SweepScreen =
  | { status: 'ready'; sha256: string; source_file: string; scope: string; config_key: string; config_label: string
      levels: number; metrics: { id: string; label: string; unit: string }[]
      constraints: { metric: string; operator: string; value: number }[]; objective: string | null; rows: ScreenRow[]
      agreement_with_stored_runs: Record<string, string>; agreement_worst: string; passing: string[] | null; rendered_passing: string | null
      lowest_passing: string | null; best: string | null; tied: string[]
      compared_with_stored: { stored_best: string; sweep_best: string; metric: string; stored_value: string; sweep_value: string
        difference: string; lower_in_sweep: boolean; percent: string | null } | null
      other_step: { config_key: string; config_label: string; level_id: string; rendered_level: string; meets_all: boolean | null
        checks: ScreenCheck[]; json_paths: Record<string, string[]> } | null
      asked: { level: number; rendered_level: string; level_id: string | null; simulated: boolean; stored_scenario: string | null }[]
      stored_feasible: string[] | null }
  | { status: 'not_ready' | 'unavailable' | 'nothing_to_screen' | 'config_not_swept' | 'metric_not_swept'; message: string }

export class ApiError extends Error {
  status: number
  code: string
  constructor(status: number, code: string, message: string) { super(message); this.status = status; this.code = code }
}

/** The local sign-in of this tab. Session storage is separate for each port, unlike a cookie, so no other local server sees it. */
const SESSION = 'pg-approver'
const approver = (): Record<string, string> => {
  const v = sessionStorage.getItem(SESSION)
  return v ? { 'X-PG-Approver': v } : {}
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  if (FRAMED && init?.method === 'POST' && path !== '/api/interpret/preview')
    throw new ApiError(0, 'EMBEDDED', 'This page is shown inside another site, where your browser keeps no session for it. Use "Open the full app" at the top.')
  const r = await fetch(path, { ...init, headers: { 'Content-Type': 'application/json', ...approver(), ...(init?.headers || {}) } })
  const ct = r.headers.get('Content-Type') || ''
  const body = ct.includes('json') ? await r.json() : await r.text()
  if (!r.ok) throw new ApiError(r.status, (body as { error?: string }).error || 'ERROR', (body as { message?: string }).message || String(body))
  return body as T
}

export const api = {
  health: () => call<Health>('/healthz'),
  catalog: () => call<CatalogInfo>('/api/catalog'),
  preview: (text: string, datasetId?: string) =>
    call<Preview>('/api/interpret/preview', { method: 'POST', body: JSON.stringify(datasetId ? { text, dataset_id: datasetId } : { text }) }),
  create: (text: string, opts: { form?: unknown; review: boolean; datasetId?: string }) =>
    call<{ id: string; state: State }>('/api/analyses', {
      method: 'POST',
      body: JSON.stringify({ text, form: opts.form, review_before_run: opts.review, ...(opts.datasetId ? { dataset_id: opts.datasetId } : {}) }),
    }),
  datasets: () => call<{ datasets: DatasetInfo[] }>('/api/datasets'),
  dataset: (id: string) => call<DatasetInfo>(`/api/datasets/${id}`),
  /** The file's bytes go up as they are; the server parses, validates and hashes them. */
  uploadDataset: async (body: Blob | string): Promise<DatasetInfo> => {
    if (FRAMED) throw new ApiError(0, 'EMBEDDED', 'This page is shown inside another site, where your browser keeps no session for it. Use "Open the full app" at the top.')
    const r = await fetch('/api/datasets', { method: 'POST', body, headers: { 'Content-Type': 'application/json' } })
    const out = await r.json().catch(() => ({}))
    if (!r.ok) throw new ApiError(r.status, (out as UploadRejected).code || (out as { error?: string }).error || 'ERROR', (out as { message?: string }).message || `upload failed (${r.status})`)
    return out as DatasetInfo
  },
  get: (id: string) => call<Summary>(`/api/analyses/${id}`),
  report: (id: string) => call<Report>(`/api/analyses/${id}/report?format=json`),
  claims: (id: string) => call<{ analysis_id: string; claims: Claim[] }>(`/api/analyses/${id}/claims`),
  confirm: (id: string, token: string | null | undefined, scope?: ScenarioScope | null) =>
    call(`/api/analyses/${id}/confirm`, { method: 'POST', body: JSON.stringify(scope ? { scenario_ids: scope.included, token } : { token }) }),
  /** Local use: signs this tab in with the code printed where ProcessGuard was started. Only then can it confirm. */
  signIn: (key: string) => call<{ session: string }>('/api/approver', { method: 'POST', body: JSON.stringify({ key }) })
    .then((r) => sessionStorage.setItem(SESSION, r.session)),
  /** Another set of scenarios. Nothing runs: the server answers with the new set and a new token to confirm. */
  selectScenarios: (id: string, scenarioIds: string[], token: string | null) =>
    call<{ scenario_scope: ScenarioScope }>(`/api/analyses/${id}/scenarios`, { method: 'POST', body: JSON.stringify({ scenario_ids: scenarioIds, token }) }),
  clarify: (id: string, answers: Record<string, unknown>) => call(`/api/analyses/${id}/clarify`, { method: 'POST', body: JSON.stringify({ answers }) }),
  sweep: () => call<Sweep>('/api/sweep'),
  sweepScreen: (id: string) => call<SweepScreen>(`/api/analyses/${id}/sweep`),
  recent: (n = 30) => call<{ analyses: Summary[] }>(`/api/analyses?recent=${n}`),
}

export type StreamStatus = 'live' | 'reconnecting' | 'lost'
const RETRY_MS = [500, 1000, 2000, 4000, 8000, 8000]
const SILENT_MS = 45_000        // the server sends a sign of life every 15 seconds
const wait = (ms: number, signal: AbortSignal) => new Promise<void>((done) => {
  const t = window.setTimeout(done, ms)
  signal.addEventListener('abort', () => { window.clearTimeout(t); done() }, { once: true })
})

/**
 * Stream persisted events with Server-Sent Events over fetch (supports every event type and resume by seq).
 * A stream that breaks off, falls silent or reaches the server's time limit is opened again after the last event seen. That only reads: the
 * analysis runs once on the server, whoever listens. After RETRY_MS.length failures in a row it gives up and says 'lost'. The end the server
 * announces is final, and so is an answer that the analysis is not there.
 */
export function streamEvents(id: string, after: number, onEvent: (e: PgEvent) => void, onEnd: (state: State | null) => void, onStatus: (s: StreamStatus) => void = () => undefined): () => void {
  const ctrl = new AbortController()
  let last = after
  /** One connection. True when nothing more will come. */
  async function once(): Promise<{ ended: boolean; progress: boolean }> {
    const one = new AbortController()
    const drop = () => one.abort()
    ctrl.signal.addEventListener('abort', drop, { once: true })
    let progress = false
    let silence = window.setTimeout(drop, SILENT_MS)
    const opened = Date.now()
    try {
      const r = await fetch(`/api/analyses/${id}/events?after=${last}`, { signal: one.signal, headers: { Accept: 'text/event-stream' } })
      if (r.status === 404 || r.status === 410) { onEnd(null); return { ended: true, progress } }
      if (!r.ok || !r.body) return { ended: false, progress }
      onStatus('live')
      const reader = r.body.getReader()
      const dec = new TextDecoder()
      let buf = ''
      for (;;) {
        const { value, done } = await reader.read()
        if (done) break
        window.clearTimeout(silence)
        silence = window.setTimeout(drop, SILENT_MS)
        buf += dec.decode(value, { stream: true })
        let i: number
        while ((i = buf.indexOf('\n\n')) >= 0) {
          const block = buf.slice(0, i)
          buf = buf.slice(i + 2)
          let type = 'message'
          let data = ''
          for (const line of block.split('\n')) {
            if (line.startsWith('event: ')) type = line.slice(7)
            else if (line.startsWith('data: ')) data += line.slice(6)
          }
          if (!data) continue
          const parsed = JSON.parse(data)
          if (type === 'stream.end') { onEnd(parsed.state); return { ended: true, progress } }
          const e = parsed as PgEvent
          if (e.seq <= last) continue
          last = e.seq
          progress = true
          onEvent(e)
        }
      }
      return { ended: false, progress: progress || Date.now() - opened > 20_000 }      // the server's own time limit is not a failure
    } catch (e) {
      if (!one.signal.aborted) console.warn('event stream interrupted', (e as Error).name)
      return { ended: false, progress }
    } finally {
      window.clearTimeout(silence)
      ctrl.signal.removeEventListener('abort', drop)
    }
  }
  ;(async () => {
    let failures = 0
    while (!ctrl.signal.aborted) {
      const { ended, progress } = await once()
      if (ended || ctrl.signal.aborted) return
      failures = progress ? 0 : failures + 1
      if (failures > RETRY_MS.length) { onStatus('lost'); return }
      onStatus('reconnecting')
      await wait(RETRY_MS[Math.max(0, failures - 1)], ctrl.signal)
    }
  })()
  return () => ctrl.abort()
}
