import {
  ArrowsClockwise, Brain, CheckCircle, Circle, CircleNotch, Cpu, FlagCheckered, Gavel, HandPalm, ListChecks,
  Lightning, MagnifyingGlass, PauseCircle, ShieldCheck, ShieldWarning, Wrench, XCircle,
} from '@phosphor-icons/react'
import { useEffect, useMemo, useRef, useState } from 'react'
import type { PgEvent, State } from '../api'
import { CONFIG_INFO, OUTCOME_INFO, metricLabel } from '../labels'
import { cx } from '../ui'

type Desc = { icon: typeof Circle; tone: 'plain' | 'state' | 'pass' | 'fail' | 'sens' | 'accent'; title: string; detail?: string }

function list(v: unknown): string {
  return Array.isArray(v) ? (v.length ? v.join(', ') : 'none') : String(v ?? '')
}

// P1: the trace reads as plain steps. The state code stays in the detail line for engineers.
export const STATE_WORDS: Record<string, string> = {
  RECEIVED: 'Request received',
  INTERPRETING: 'Reading your request',
  VALIDATED: 'Request checked',
  EXECUTING_TOOLS: 'Looking up stored results',
  OUTCOME_DECIDED: 'Result decided',
  EXPLAINING: 'Writing the explanation',
  VERIFYING: 'Checking the explanation',
  REPAIRING: 'Fixing the explanation',
  AWAITING_CLARIFICATION: 'Waiting for your answer',
  COMPLETED: 'Done',
  COMPLETED_FALLBACK: 'Done with the deterministic report',
  REJECTED_UNSUPPORTED: 'Stopped: outside what was simulated',
  FAILED: 'Stopped with an error',
}

/** Human-readable line for one persisted event. Text is derived from the event payload only. */
export function describe(e: PgEvent): Desc {
  const p = e.payload as Record<string, any>
  switch (e.type) {
    case 'state.changed':
      return { icon: ArrowsClockwise, tone: 'state', title: STATE_WORDS[p.to] ?? String(p.to), detail: `state ${p.from ?? 'start'} to ${p.to}` }
    case 'llm.call.started':
      return { icon: Brain, tone: 'plain', title: `${callNoun(p.provider)} call: ${p.stage}`, detail: `${providerWords(p.provider, p.model)}, attempt ${p.attempt}, try ${p.try}` }
    case 'llm.call.completed':
      return { icon: Brain, tone: p.route && p.route.verified === false ? 'sens' : 'plain', title: `${callNoun(p.provider)} returned: ${p.stage}`, detail: [p.cached ? 'served from cache' : `${p.latency_ms} ms`, routeWords(p.route)].filter(Boolean).join(', ') }
    case 'llm.call.failed':
      return { icon: XCircle, tone: 'fail', title: p.reply_received ? `Model reply refused: ${p.stage}` : `Model call failed: ${p.stage}`, detail: `${p.code}${p.final ? ', final' : ', retrying'}` }
    case 'llm.call.not_started':
      return { icon: ShieldWarning, tone: 'sens', title: `Model call not made: ${p.stage}`, detail: 'the call limit of this analysis is used up' }
    case 'request.structured':
      return { icon: ListChecks, tone: 'accent', title: 'Structured request received', detail: 'built in the form; no interpretation call' }
    case 'request.interpreted': {
      const i = p.interpreted || {}
      return { icon: MagnifyingGlass, tone: 'accent', title: 'Request interpreted', detail: `${(i.constraints || []).length} limit(s), objective ${i.objective ? metricLabel(i.objective.metric) : 'none'}, ${(i.clarifications || []).length} question(s), ${(i.unsupported || []).length} unsupported` }
    }
    case 'request.validated':
      return { icon: Gavel, tone: p.status === 'valid' ? 'pass' : 'sens', title: p.status === 'valid' ? 'Request passed all validation rules' : `Request failed validation (${p.status})`, detail: p.failures ? `${p.failures.length} rule(s) failed, sent back for one repair` : 'rules R1 to R13' }
    case 'clarification.required':
      return { icon: HandPalm, tone: 'sens', title: 'Waiting for your answer', detail: `${(p.clarifications || []).length} question(s); no default is assumed` }
    case 'clarification.answered':
      return { icon: CheckCircle, tone: 'accent', title: 'Answer received' }
    case 'scenarios.proposed':
      return { icon: HandPalm, tone: 'sens', title: 'Scenarios shown for confirmation', detail: (p.included || []).length ? `${p.included.join(', ')}; nothing runs before you confirm` : 'not certain, so you choose them' }
    case 'request.confirmed':
      return { icon: CheckCircle, tone: 'accent', title: 'Run confirmed by you', detail: p.scenario_ids ? `scenarios ${p.scenario_ids.join(', ')}` : p.patched ? 'with edits' : undefined }
    case 'review.skipped':
      return { icon: Circle, tone: 'plain', title: 'Review skipped', detail: 'only unsupported items; nothing would run' }
    case 'plan.created':
      return { icon: ListChecks, tone: 'plain', title: `Planned ${(p.steps || []).length} lookups`, detail: 'deterministic plan, no model involved' }
    case 'tool.started':
      return { icon: Wrench, tone: 'plain', title: `Lookup ${p.seq} started`, detail: String(p.key) }
    case 'tool.completed':
      return { icon: Cpu, tone: 'plain', title: `Lookup ${p.seq} done`, detail: `result ${p.result_id}, ${p.n_json_paths} stored value(s) read, ${p.duration_ms} ms` }
    case 'tool.skipped':
      return { icon: Circle, tone: 'plain', title: `Lookup ${p.seq} skipped`, detail: `${p.key} needs ${p.reason}` }
    case 'outcome.decided':
      return outcomeDesc(p)
    case 'claims.built':
      return { icon: ShieldCheck, tone: 'plain', title: `${p.count} facts locked, each traced to its source`, detail: 'claims with provenance' }
    case 'deterministic_report.ready':
      return { icon: FlagCheckered, tone: 'plain', title: 'Deterministic report ready', detail: `${p.chars} characters` }
    case 'explain.started':
      return { icon: Brain, tone: 'plain', title: `Explanation attempt ${p.attempt}` }
    case 'verify.passed':
      return { icon: ShieldCheck, tone: 'pass', title: `All 12 verifier checks passed (attempt ${p.attempt})`, detail: `V1 to V12; ${p.placeholders_checked} placeholders, ${p.assertions_checked} assertions checked` }
    case 'verify.failed':
      return { icon: ShieldWarning, tone: 'fail', title: `Verifier rejected explanation attempt ${p.attempt}`, detail: `failed checks: ${list(p.codes)}` }
    case 'repair.started':
      return { icon: Wrench, tone: 'sens', title: `Repair requested (attempt ${p.attempt})`, detail: list(p.codes) }
    case 'fallback.used':
      return { icon: ShieldWarning, tone: 'sens', title: 'Fallback used', detail: String(p.reason) }
    case 'analysis.completed':
      return { icon: FlagCheckered, tone: 'pass', title: STATE_WORDS[p.state] ?? `Finished: ${p.state}`, detail: `state ${p.state}` }
    case 'analysis.failed':
      return { icon: XCircle, tone: 'fail', title: `Failed: ${p.code}`, detail: String(p.message || '') }
    case 'analysis.resumed':
      return { icon: ArrowsClockwise, tone: 'sens', title: 'Resumed after restart', detail: `from ${p.from_state}` }
    case 'replay.verified':
      return { icon: ShieldCheck, tone: 'pass', title: 'Replay matched stored claims' }
    case 'model.circuit_open':
      return { icon: Lightning, tone: 'sens', title: 'Circuit breaker open', detail: 'using the deterministic mock' }
    default:
      return { icon: Circle, tone: 'plain', title: e.type }
  }
}

// M5: the trace names what actually answered. The mock is a deterministic template, not a model.
function callNoun(provider?: string): string {
  return provider === 'mock' ? 'Template' : provider === 'fault_injection' ? 'Test fault injector' : 'Model'
}
function providerWords(provider?: string, model?: string): string {
  return provider === 'mock' ? 'deterministic, no AI model' : `${provider ?? 'unknown'}${model ? ` ${model}` : ''}`
}
function routeWords(route?: { verified?: boolean }): string {
  if (!route) return ''
  return route.verified ? 'model and provider identity verified' : 'identity not confirmed by the router'
}

// M5 (P0-2): a comparison without limits is not a feasibility check, so it is never described with a feasible set.
export function outcomeDesc(p: { class?: string; feasible_set?: string[]; best?: string | null }): Desc {
  if (p.class === 'COMPARISON_ONLY')
    return { icon: FlagCheckered, tone: 'accent', title: 'Outcome: comparison of the tested scenarios', detail: `compared ${list(p.feasible_set)}; no limits were checked${p.best ? `; ranked first on your objective: ${p.best}` : ''}` }
  return { icon: FlagCheckered, tone: p.class === 'INFEASIBLE' ? 'fail' : p.class?.startsWith('FEASIBLE') ? 'pass' : 'accent', title: `Outcome: ${OUTCOME_INFO[p.class ?? '']?.label.toLowerCase() ?? p.class}`, detail: `meets every checked limit: ${list(p.feasible_set)}${p.best ? `; best on your objective: ${p.best}` : ''}` }
}

const TONE: Record<Desc['tone'], string> = {
  plain: 'text-muted', state: 'text-ink', pass: 'text-pass', fail: 'text-fail', sens: 'text-sens', accent: 'text-accent',
}

export function TracePanel({ events, live, configId }: { events: PgEvent[]; live: boolean; configId?: string }) {
  const [compact, setCompact] = useState(false)
  const ref = useRef<HTMLOListElement>(null)
  const t0 = events.length ? Date.parse(events[0].ts) : 0
  const shown = useMemo(() => (compact ? events.filter((e) => !['tool.started', 'llm.call.started'].includes(e.type)) : events), [events, compact])

  useEffect(() => {
    const el = ref.current
    if (el) el.scrollTop = el.scrollHeight
  }, [shown.length])

  return (
    <section className="flex max-h-[calc(100dvh-160px)] flex-col overflow-hidden rounded-[var(--radius-panel)] border border-line bg-surface" data-testid="trace">
      <header className="grid gap-1 border-b border-line px-4 py-3">
        <div className="flex items-center justify-between">
          <h2 className="text-[15px] font-semibold">Execution trace</h2>
          <span className={cx('inline-flex items-center gap-1.5 text-xs font-semibold', live ? 'text-accent' : 'text-muted')} data-testid="trace-status">
            {live ? <span className="live-dot inline-block size-2 rounded-full bg-accent" /> : <PauseCircle size={14} />}
            {live ? 'Streaming' : 'Idle'}
          </span>
        </div>
        <p className="text-xs leading-relaxed text-muted">
          Persisted events streamed over SSE as they are written. No narration is generated.
          {configId ? <> Configuration: {CONFIG_INFO[configId]?.short}.</> : null}
        </p>
        <label className="inline-flex items-center gap-2 text-xs text-ink-2">
          <input type="checkbox" checked={compact} onChange={(e) => setCompact(e.target.checked)} className="accent-[var(--color-accent)]" /> Hide start events
        </label>
      </header>
      <ol ref={ref} className="flex-1 overflow-y-auto px-2 py-2">
        {shown.length === 0 && (
          <li className="flex items-center gap-2 px-2 py-3 text-sm text-muted">
            <CircleNotch className="animate-spin" size={16} /> Waiting for the first event
          </li>
        )}
        {shown.map((e) => {
          const d = describe(e)
          const Icon = d.icon
          return (
            <li key={e.seq} className="enter grid grid-cols-[34px_20px_minmax(0,1fr)_auto] items-start gap-1.5 rounded-[6px] px-2 py-1.5 hover:bg-sunken" data-testid="trace-event" data-type={e.type}>
              <span className="num pt-0.5 text-[11px] text-muted">#{e.seq}</span>
              <Icon size={16} weight={d.tone === 'state' ? 'bold' : 'regular'} className={cx('mt-0.5', TONE[d.tone])} />
              <span className="min-w-0">
                <span className={cx('block truncate text-[13px]', d.tone === 'state' ? 'font-semibold' : 'font-medium', TONE[d.tone] === 'text-muted' ? 'text-ink-2' : TONE[d.tone])}>{d.title}</span>
                {d.detail && <span className="block truncate text-xs text-muted" title={d.detail}>{d.detail}</span>}
              </span>
              <span className="num whitespace-nowrap pt-0.5 text-right text-[11px] text-muted">+{Math.max(0, Date.parse(e.ts) - t0)} ms</span>
            </li>
          )
        })}
      </ol>
    </section>
  )
}

export type StageStatus = 'pending' | 'active' | 'done' | 'waiting' | 'skipped' | 'warn' | 'fail'

export function stageStatuses(events: PgEvent[], state: State | undefined, review: boolean): { id: string; title: string; status: StageStatus; note?: string }[] {
  const has = (t: string) => events.some((e) => e.type === t)
  const count = (t: string) => events.filter((e) => e.type === t).length
  const reached = (s: string) => events.some((e) => e.type === 'state.changed' && e.payload.to === s)
  const rejected = state === 'REJECTED_UNSUPPORTED'
  const out: { id: string; title: string; status: StageStatus; note?: string }[] = []
  out.push({ id: 'interpret', title: 'Interpret', status: has('request.interpreted') ? 'done' : state === 'INTERPRETING' || state === 'RECEIVED' ? 'active' : 'pending' })
  const validDone = events.some((e) => e.type === 'request.validated' && e.payload.status === 'valid')
  out.push({ id: 'validate', title: 'Validate', status: state === 'AWAITING_CLARIFICATION' ? 'waiting' : validDone ? 'done' : has('request.interpreted') ? 'active' : 'pending', note: state === 'AWAITING_CLARIFICATION' ? 'needs your answer' : undefined })
  if (review || has('scenarios.proposed')) out.push({ id: 'review', title: 'Review', status: has('request.confirmed') ? 'done' : has('review.skipped') ? 'skipped' : state === 'VALIDATED' ? 'waiting' : 'pending', note: has('review.skipped') ? 'nothing to run' : state === 'VALIDATED' ? 'waiting for you' : undefined })
  out.push({ id: 'tools', title: 'Compute', status: rejected ? 'skipped' : has('outcome.decided') ? 'done' : state === 'EXECUTING_TOOLS' ? 'active' : 'pending', note: rejected ? 'No calculation was run' : undefined })
  // A declined request is decided without lookups or claims (nothing to cite): its decision is the decline itself.
  out.push({ id: 'outcome', title: 'Decide', status: rejected || has('claims.built') ? 'done' : 'pending', note: rejected ? 'Request declined' : undefined })
  const fails = count('verify.failed')
  // Count repair rounds, not failed checks: after the last failed attempt there is no repair, only the fallback.
  const repairs = count('repair.started')
  const explainNote = rejected ? 'not needed' : has('fallback.used') ? `${fails} attempt${fails === 1 ? '' : 's'} rejected` : repairs ? `${repairs} repair${repairs > 1 ? 's' : ''}` : undefined
  out.push({ id: 'explain', title: 'Explain', status: rejected ? 'skipped' : reached('VERIFYING') ? (fails ? 'warn' : 'done') : state === 'EXPLAINING' || state === 'REPAIRING' ? 'active' : 'pending', note: explainNote })
  out.push({ id: 'verify', title: 'Verify', status: rejected ? 'skipped' : has('verify.passed') ? 'done' : has('fallback.used') ? 'fail' : state === 'VERIFYING' ? 'active' : 'pending', note: has('fallback.used') ? 'fallback shown' : undefined })
  return out
}

export function StageRail({ stages }: { stages: ReturnType<typeof stageStatuses> }) {
  return (
    <ol className="grid grid-cols-3 gap-x-2 gap-y-3 sm:auto-cols-fr sm:grid-flow-col sm:grid-cols-none" data-testid="stage-rail">
      {stages.map((s) => (
        <li key={s.id} className="grid content-start gap-1.5" data-stage={s.id} data-status={s.status}>
          <span
            className={cx(
              'h-1.5 rounded-full',
              s.status === 'done' && 'bg-pass',
              s.status === 'active' && 'bg-accent live-dot',
              s.status === 'waiting' && 'bg-sens',
              s.status === 'warn' && 'bg-sens',
              s.status === 'fail' && 'bg-fail',
              (s.status === 'pending' || s.status === 'skipped') && 'bg-line',
            )}
          />
          <span className="flex items-center gap-1.5 text-[13px] font-medium">
            {s.status === 'done' && <CheckCircle size={14} weight="fill" className="text-pass" />}
            {s.status === 'active' && <CircleNotch size={14} className="animate-spin text-accent" />}
            {s.status === 'waiting' && <HandPalm size={14} weight="fill" className="text-sens" />}
            {s.status === 'warn' && <Wrench size={14} weight="fill" className="text-sens" />}
            {s.status === 'fail' && <XCircle size={14} weight="fill" className="text-fail" />}
            <span className={s.status === 'pending' || s.status === 'skipped' ? 'text-muted' : ''}>{s.title}</span>
          </span>
          {s.note && <span className="text-xs text-muted">{s.note}</span>}
        </li>
      ))}
    </ol>
  )
}
