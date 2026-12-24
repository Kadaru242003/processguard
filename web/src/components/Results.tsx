import { CheckCircle, Prohibit, SealCheck, ShieldWarning, Trophy, Warning, WarningOctagon, X, XCircle } from '@phosphor-icons/react'
import { useEffect, useRef, useState } from 'react'
import type { BoundedComparison, Claim, Report, StageModelUsage, TokenSection } from '../api'
import { CONFIG_INFO, configInfo, CONFIG_ORIGIN_LABEL, FLAG_LABEL, METRIC_SHORT, OP_LABEL, OUTCOME_INFO, SCENARIO_INFO, STABILITY_LABEL, UNSUPPORTED_LABEL, metricLabel, outcomeTitle } from '../labels'
import { Mono, Panel, SensTag, Tag, Verdict, cx, shortHash } from '../ui'

export type OpenClaim = (id: string) => void

const VERIFIER_RULES: Record<string, string> = {
  V1: 'Explanation matches the required schema',
  V2: 'Every placeholder points to a real claim and field',
  V3: 'Every cited claim has complete provenance',
  V4: 'Every assertion matches the computed result',
  V5: 'No recommendation, and no ranking, that the request and outcome do not allow',
  V6: 'Pass and fail statements cite matching claims',
  V7: 'Every limit, scenario and sensitivity flag is covered',
  V8: 'No free numbers outside claim placeholders',
  V9: 'No forbidden vocabulary',
  V10: 'All claims share the analysis configuration',
  V11: 'No claims about untested settings, real plants, safety or money',
  V12: 'Every statistic is named as computed: a 95th percentile is never called a mean, nor a mean a percentile',
}

/* ---------------------------------------------------------------- outcome banner */
export function OutcomeBanner({ report, claims, openClaim }: { report: Report; claims: Claim[]; openClaim: OpenClaim }) {
  const o = report.outcome!
  const info = OUTCOME_INFO[o.cls]
  const outcomeClaim = claims.find((c) => c.type === 'outcome')
  const sensitive = o.flags.filter((f) => f.code.startsWith('SENSITIVE'))
  // Parts of the question the stored runs cannot answer (for example a phosphorus limit). The outcome above is
  // computed without them; say so here instead of leaving it to the deterministic report.
  const unsupported = report.request?.unsupported || []
  const left = (report.request?.clauses || []).filter((c) => c.status === 'excluded')
  const unused = (report.request?.clauses || []).filter((c) => c.status === 'unused')
  const Icon = info.tone === 'fail' ? WarningOctagon : info.tone === 'pass' ? CheckCircle : SealCheck
  return (
    <section
      data-testid="outcome-banner"
      data-outcome={o.cls}
      className={cx(
        'enter overflow-hidden rounded-[var(--radius-panel)] border-2',
        info.tone === 'fail' && 'border-fail bg-fail-soft',
        info.tone === 'pass' && 'border-pass-line bg-pass-soft',
        info.tone === 'neutral' && 'border-line bg-surface',
      )}
    >
      {left.length > 0 && (
        <div className="grid gap-1.5 border-b-2 border-sens-line bg-sens-soft px-6 py-4 text-sens" data-testid="partial-answer">
          <span className="flex items-center gap-2 text-[17px] font-semibold"><Warning size={22} weight="fill" className="shrink-0" /> Partial answer: this does not answer your whole question</span>
          <p className="text-[15px]">You chose to leave {left.length === 1 ? 'this part' : 'these parts'} out. Nothing below was checked against {left.length === 1 ? 'it' : 'them'}:</p>
          <ul className="grid gap-1 text-[15px] font-medium">
            {left.map((c, i) => <li key={i} data-testid="left-out"><q>{c.text}</q></li>)}
          </ul>
        </div>
      )}
      {unused.length > 0 && (
        <p className="border-b border-line bg-sunken px-6 py-3 text-sm text-ink-2" data-testid="unused-parts">
          Read as background, not as a condition: {unused.map((c, i) => <span key={i}>{i > 0 && ', '}<q>{c.text}</q></span>)}. Nothing below checks {unused.length === 1 ? 'it' : 'them'}.
        </p>
      )}
      <div className="grid items-start gap-4 p-5 sm:grid-cols-[auto_minmax(0,1fr)] sm:p-6">
        <Icon size={40} weight="fill" aria-hidden className={cx('hidden sm:block', info.tone === 'fail' ? 'text-fail' : info.tone === 'pass' ? 'text-pass' : 'text-accent')} />
        <div className="grid gap-2">
          <div className="flex flex-wrap items-center gap-3">
            <span className={cx('text-xs font-semibold uppercase tracking-[0.08em]', info.tone === 'fail' ? 'text-fail' : info.tone === 'pass' ? 'text-pass' : 'text-accent-ink')} title={`Outcome code ${o.cls}`} data-testid="outcome-label">{info.label}</span>
            {outcomeClaim && (
              <button onClick={() => openClaim(outcomeClaim.claim_id)} className="num rounded-full border border-current/20 px-2 py-0.5 text-[11px] text-ink-2 hover:bg-surface">
                {outcomeClaim.claim_id}
              </button>
            )}
          </div>
          <h2 className={cx('text-balance text-[24px] font-semibold leading-tight tracking-tight sm:text-[28px]', info.tone === 'fail' ? 'text-fail' : 'text-ink')}>{outcomeTitle(o.cls, left.length > 0)}</h2>
          <p className="text-[17px] text-ink-2" data-testid="outcome-headline">{o.headline}</p>
          {o.comparison && <BoundedComparisonPanel c={o.comparison} claims={claims} openClaim={openClaim} />}
          {!o.comparison && (o.best || o.closest_under_priority) && (
            <p className="flex items-start gap-2 text-[15px] text-ink">
              <Trophy size={18} weight="fill" className="mt-0.5 shrink-0 text-accent" />
              <span>{o.best ? <>Best on your objective: <b className="num">{o.best}</b>{SCENARIO_INFO[o.best] ? ` (${SCENARIO_INFO[o.best]})` : ''}</> : <>Closest under your priority: <b className="num">{o.closest_under_priority}</b></>}</span>
            </p>
          )}
        </div>
      </div>
      {unsupported.length > 0 && (
        <div className="grid gap-2 border-t border-line bg-sunken px-6 py-4" data-testid="partially-unsupported">
          <span className="flex items-center gap-2 text-[15px] font-semibold text-ink">
            <Prohibit size={18} weight="bold" className="text-fail" />
            Not answered: {unsupported.length === 1 ? 'one part' : `${unsupported.length} parts`} of your question
          </span>
          <ul className="grid gap-2">
            {unsupported.map((x, i) => (
              <li key={i} className="grid gap-1 sm:grid-cols-[180px_minmax(0,1fr)] sm:gap-4" data-testid="partial-unsupported-reason" data-code={x.code}>
                <span title={x.code}><Tag>{UNSUPPORTED_LABEL[x.code] ?? x.code}</Tag></span>
                <span className="text-[15px] text-ink-2">
                  You asked: <q className="font-medium text-ink">{x.source_span}</q>. {x.explanation} Nothing above was ranked or checked against it.
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {sensitive.length > 0 && (
        <div className="flex items-center gap-3 border-t-2 border-sens-line bg-sens-soft px-6 py-3 text-[15px] font-medium text-sens" data-testid="sensitivity-alert">
          <Warning size={22} weight="fill" className="shrink-0" />
          <span>
            Sensitivity warning: {sensitive.map((f) => `${f.scenario_id} is ${FLAG_LABEL[f.code].toLowerCase()}`).join('; ')}. This result changes under another tested configuration. See the sensitivity panel.
          </span>
        </div>
      )}
    </section>
  )
}

/* ---------------------------------------------------------------- bounded comparison (M4 review 3) */
const COMPARISON_STATUS: Record<BoundedComparison['status'], string> = {
  WINNER: 'ranks first among the compared scenarios',
  TIE: 'Tied within the materiality threshold. No scenario is ranked ahead.',
  MISSING_VALUE: 'No ranking: a value is missing.',
  INVALID_SCOPE: 'No ranking: a comparison needs at least two scenarios.',
}

/** P1: a comparison winner can be worse on another metric (D07: S100 wins on OCI but has far more ammonia violation time).
 * Read only from the backend's ranking claims: a compared scenario other than the winner that is lowest on another metric by
 * more than the materiality threshold. Values are the claims' own rendered strings; nothing is computed or formatted here. */
export function comparisonTradeoffs(c: BoundedComparison, claims: Claim[]): { metric: string; better: string; ranking: Claim; values: Claim[] }[] {
  if (c.status !== 'WINNER' || !c.winner) return []
  const mv = claims.filter((x) => x.type === 'metric_value')
  return claims
    .filter((rk) => rk.type === 'ranking' && rk.metric_id && rk.metric_id !== c.metric)
    .filter((rk) => c.scenarios.includes(rk.rendered) && rk.rendered !== c.winner && lowestVerdict(rk, mv).kind === 'best')
    .map((rk) => ({
      metric: rk.metric_id!,
      better: rk.rendered,
      ranking: rk,
      values: c.scenarios.map((s) => mv.find((x) => x.scenario_id === s && x.metric_id === rk.metric_id)).filter((x): x is Claim => !!x),
    }))
}

function BoundedComparisonPanel({ c, claims, openClaim }: { c: BoundedComparison; claims: Claim[]; openClaim: OpenClaim }) {
  const refs = c.claim_refs
  const tradeoffs = comparisonTradeoffs(c, claims)
  const chip = (id: string | null | undefined) =>
    id ? (
      <button onClick={() => openClaim(id)} className="num rounded-full border border-line px-2 py-0.5 text-[11px] text-ink-2 hover:bg-surface">
        {id}
      </button>
    ) : null
  return (
    <div className="grid gap-2 text-[15px] text-ink" data-testid="bounded-comparison" data-status={c.status}>
      <p className="flex items-center gap-2" data-testid="comparison-result">
        <Trophy size={18} weight="fill" className="text-accent" />
        {c.status === 'WINNER' && c.winner ? (
          <span>
            <b className="num">{c.winner}</b> {COMPARISON_STATUS.WINNER} on {metricLabel(c.metric)} ({c.better} is better)
          </span>
        ) : (
          <span>{COMPARISON_STATUS[c.status]}</span>
        )}
      </p>
      <dl className="grid w-fit grid-cols-[auto_auto_auto] items-center gap-x-4 gap-y-1">
        {c.scenarios.map((s) => (
          <div key={s} className="contents" data-testid={`comparison-value-${s}`}>
            <dt className="num font-semibold">{s}</dt>
            <dd className="num">{c.rendered_values?.[s] ?? 'missing'}</dd>
            <dd>{chip(refs?.values[s])}</dd>
          </div>
        ))}
        {c.status === 'WINNER' && (
          <div className="contents" data-testid="comparison-difference">
            <dt className="text-muted">{c.runner_up} minus {c.winner}</dt>
            <dd className="num">{c.rendered_difference}</dd>
            <dd>{chip(refs?.difference)}</dd>
          </div>
        )}
      </dl>
      {tradeoffs.length > 0 && (
        <div className="grid gap-1 rounded-lg border border-sens-line bg-sens-soft px-3 py-2 text-[15px] text-sens" data-testid="comparison-tradeoffs">
          {tradeoffs.map((t) => (
            <p key={t.metric} className="flex flex-wrap items-center gap-2" data-testid={`tradeoff-${t.metric}`}>
              <Warning size={18} weight="fill" className="shrink-0" />
              <span>
                Trade-off: <b className="num">{t.better}</b> is better on {metricLabel(t.metric).toLowerCase()} (
                {t.values.map((v, i) => (
                  <span key={v.claim_id}>
                    {i > 0 && ', '}
                    <button onClick={() => openClaim(v.claim_id)} className="num hover:underline">{v.scenario_id} {v.rendered}</button>
                  </span>
                ))}
                ).
              </span>
              {chip(t.ranking.claim_id)}
            </p>
          ))}
        </div>
      )}
      <p className="text-sm text-muted" data-testid="comparison-scope">
        Only the compared tested scenarios ({c.scenarios.join(', ')}) were ranked. This is not a global best and not a recommendation.
      </p>
    </div>
  )
}

/* ---------------------------------------------------------------- constraint matrix */
/** The row label uses the backend threshold string with the most decimals for that limit, so it is never coarser
 * than any value in the row (for example "1.00000 d" next to "0.99999 d", not "1.00 d"). Strings only, no formatting. */
function thresholdLabel(cr: Claim[], index: number) {
  const row = cr.filter((x) => x.constraint?.index === index)
  return row.reduce((best, x) => (x.constraint!.rendered_threshold.length > best.length ? x.constraint!.rendered_threshold : best), '')
}

export function ConstraintMatrix({ report, claims, openClaim }: { report: Report; claims: Claim[]; openClaim: OpenClaim }) {
  const req = report.request!
  const cr = claims.filter((c) => c.type === 'constraint_result')
  const scen = req.scenario_ids
  const feasible = new Set(report.outcome?.feasible_set || [])
  if (!req.constraints.length) return null
  return (
    <Panel className="overflow-hidden" data-testid="constraint-matrix">
      <header className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2 px-5 pb-3 pt-5">
        <div className="grid min-w-[min(100%,20rem)] flex-1 gap-1">
          <h3 className="text-lg font-semibold">Your limits, scenario by scenario</h3>
          <p className="text-sm text-muted">PASS and FAIL are decided on unrounded values. Extra decimals appear when a value is close to its limit.</p>
        </div>
        <span className="text-sm text-muted sm:text-right">
          {configInfo(req.config_id, Boolean(report.dataset)).title}
          {req.config_origin === 'default' && <span className="block text-xs" data-testid="matrix-config-origin">{CONFIG_ORIGIN_LABEL.default}</span>}
        </span>
      </header>
<p className="px-5 pb-2 text-xs text-muted sm:hidden">Swipe the table sideways to see every column.</p>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[15px]">
          <thead>
            <tr className="border-y border-line bg-sunken text-left text-[13px] text-ink-2">
              <th className="px-5 py-2.5 font-medium">Limit</th>
              {scen.map((s) => (
                <th key={s} className="min-w-[9.5rem] px-4 py-2.5 font-medium">
                  <span className="num font-semibold text-ink">{s}</span> <span className="text-muted">{SCENARIO_INFO[s]}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {req.constraints.map((c, i) => (
              <tr key={i} className="border-b border-line align-top last:border-b-0">
                <th scope="row" className="min-w-[10rem] px-5 py-4 text-left font-medium">
                  {metricLabel(c.metric)}
                  <div className="num mt-0.5 text-[13px] font-normal text-muted">
                    {OP_LABEL[c.operator]} {thresholdLabel(cr, i)}
                  </div>
                </th>
                {scen.map((s) => {
                  const cl = cr.find((x) => x.scenario_id === s && x.constraint?.index === i)
                  if (!cl?.constraint) return <td key={s} className="px-4 py-4 text-muted">No data</td>
                  const k = cl.constraint
                  const stab = cl.sensitivity.result_stability
                  return (
                    <td key={s} className="px-4 py-4" data-testid={`cell-${s}-${i}`} data-verdict={k.verdict}>
                      <button onClick={() => openClaim(cl.claim_id)} className="group grid w-full gap-1.5 rounded-[var(--radius-control)] text-left">
                        <span className="flex items-center gap-2">
                          <Verdict verdict={k.verdict} />
                          <span className="num whitespace-nowrap text-[17px] font-semibold group-hover:underline">{cl.rendered}</span>
                        </span>
                        <span className="num whitespace-nowrap text-[13px] text-muted">
                          {k.precision_raised && <>vs {OP_LABEL[k.operator]} {k.rendered_threshold}, </>}
                          {k.verdict === 'PASS' ? <>margin {k.rendered_margin}</> : <>exceeds by {k.rendered_exceedance}</>}
                          <span className="ml-2 text-[11px]">{cl.claim_id}</span>
                        </span>
                        {k.precision_raised && <span className="text-xs font-medium text-accent-ink">Precision raised near the limit</span>}
                        {stab && stab !== 'STABLE_ACROSS_TESTED_CONFIGS' && stab !== 'NOT_APPLICABLE' && <SensTag>{FLAG_LABEL[stab] || stab}</SensTag>}
                      </button>
                    </td>
                  )
                })}
              </tr>
            ))}
            <tr className="bg-sunken">
              <th scope="row" className="px-5 py-3 text-left text-sm font-semibold">Meets all limits</th>
              {scen.map((s) => (
                <td key={s} className="px-4 py-3">
                  {feasible.has(s) ? (
                    <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-pass"><CheckCircle size={16} weight="fill" /> Yes</span>
                  ) : (
                    <span className="inline-flex items-center gap-1.5 text-sm font-semibold text-fail"><XCircle size={16} weight="fill" /> No</span>
                  )}
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>
    </Panel>
  )
}

/* ---------------------------------------------------------------- sensitivity */
export function SensitivityPanel({ report, claims, openClaim }: { report: Report; claims: Claim[]; openClaim: OpenClaim }) {
  const req = report.request!
  const cr = claims.filter((c) => c.type === 'constraint_result' && c.sensitivity.per_config_display)
  const feas = claims.find((c) => c.type === 'feasibility')
  const byCfg = (feas?.detail.feasible_set_by_config || null) as Record<string, string[]> | null
  if (!cr.length) return null
  const anySensitive = cr.some((c) => c.sensitivity.result_stability?.startsWith('SENSITIVE'))
  const uploaded = Boolean(report.dataset)
  const keys = uploaded ? ['A', 'B'] : ['A', 'B', 'C', 'D']
  return (
    <Panel className={cx('overflow-hidden', anySensitive && 'border-2 border-sens-line')} data-testid="sensitivity-panel">
      <header className={cx('grid gap-1 px-5 pb-3 pt-5', anySensitive && 'bg-sens-soft')}>
        <h3 className="flex items-center gap-2 text-lg font-semibold">
          {anySensitive ? <Warning size={20} weight="fill" className="text-sens" /> : <CheckCircle size={20} weight="fill" className="text-pass" />}
          {uploaded ? 'Does the answer hold at both uploaded timesteps?' : 'Does the answer hold across all four tested configurations?'}
        </h3>
        <p className="text-sm text-ink-2">
          {uploaded
            ? anySensitive
              ? 'No. At least one PASS or FAIL changes between your 1-minute and 15-minute results.'
              : 'Yes. Every PASS and FAIL is the same in your 1-minute and 15-minute results.'
            : anySensitive
              ? 'No. At least one PASS or FAIL changes with the simulation timestep or the storm-bypass routing.'
              : 'Yes. Every PASS and FAIL is the same in all four configurations.'}
        </p>
      </header>
<p className="px-5 pb-2 text-xs text-muted sm:hidden">Swipe the table sideways to see every column.</p>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[14px]">
          <thead>
            <tr className="border-y border-line bg-sunken text-left text-[12px] text-ink-2">
              <th className="px-5 py-2 font-medium">Scenario and limit</th>
              {keys.map((k) => (
                <th key={k} className={cx('px-2.5 py-2 font-medium', CONFIG_INFO[req.config_id].key === k && 'bg-accent-soft text-accent-ink')}>
                  <b className="num">{k}</b> {uploaded ? configInfo(k === 'A' ? 'ref_1min' : 'ref_15min', true).short : Object.values(CONFIG_INFO).find((c) => c.key === k)?.short}
                  {CONFIG_INFO[req.config_id].key === k && <span className="ml-1 text-[11px]">(this run)</span>}
                </th>
              ))}
              <th className="px-3 py-2 font-medium">Stability</th>
            </tr>
          </thead>
          <tbody>
            {cr.map((c) => {
              const stab = c.sensitivity.result_stability || ''
              const sens = stab.startsWith('SENSITIVE')
              return (
                <tr key={c.claim_id} className={cx('border-b border-line last:border-b-0', sens && 'bg-sens-soft/60')}>
                  <th scope="row" className="min-w-[9rem] px-5 py-2.5 text-left font-medium">
                    <span className="num">{c.scenario_id}</span> <span className="text-ink-2">{METRIC_SHORT[c.metric_id || ''] || c.metric_id}</span>
                    <button onClick={() => openClaim(c.claim_id)} className="num ml-2 text-[11px] text-muted hover:text-accent">{c.claim_id}</button>
                  </th>
                  {keys.map((k) => {
                    const d = c.sensitivity.per_config_display?.[k]
                    return (
                      <td key={k} className={cx('px-2.5 py-2.5', CONFIG_INFO[req.config_id].key === k && 'bg-accent-soft/50')} data-testid={`sens-${c.scenario_id}-${k}`}>
                        {d ? (
                          <span className="inline-flex items-center gap-2 whitespace-nowrap">
                            <Verdict verdict={d.verdict} size="sm" />
                            <Mono>{d.observed}</Mono>
                          </span>
                        ) : '-'}
                      </td>
                    )
                  })}
                  <td className="whitespace-nowrap px-2.5 py-2.5">{sens ? <SensTag>{FLAG_LABEL[stab] || stab}</SensTag> : <span className="inline-flex items-center gap-1 text-[13px] text-ink-2"><CheckCircle size={14} weight="bold" className="text-muted" />Stable</span>}</td>
                </tr>
              )
            })}
            {byCfg && (
              <tr className="bg-sunken">
                <th scope="row" className="px-5 py-2.5 text-left text-[13px] font-semibold">Scenarios meeting all limits</th>
                {keys.map((k) => (
                  <td key={k} className="num px-2.5 py-2.5 text-[13px] font-semibold" data-testid={`feasible-${k}`}>
                    {byCfg[k]?.length ? byCfg[k].join(', ') : <span className="text-fail">none</span>}
                  </td>
                ))}
                <td className="min-w-[8rem] px-2.5 py-2.5 text-[13px] text-muted">{STABILITY_LABEL[feas?.sensitivity.result_stability || ''] || ''}</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <p className="px-5 py-3 text-xs text-muted">
        {uploaded
          ? 'A is your 1-minute result and B your 15-minute result, as your file gives them. ProcessGuard did not check how they were simulated, and nothing is interpolated.'
          : 'A and B use the MATLAB reference storm-bypass routing; C and D use the package routing. A and C step every minute; B and D every 15 minutes. Values are the stored results of each configuration, never interpolated.'}
      </p>
    </Panel>
  )
}

/* ---------------------------------------------------------------- metrics comparison */
// M5 (P0-3): the "Lowest" cell is read from the ranking claim's own fields. A best that is not material (other
// scenarios within the catalogue's materiality threshold, `tied_with_best`) is never shown as a winner: identical
// values read "Tie", different-but-immaterial values read "No material difference".
export function lowestVerdict(rk: Claim, metricValues: Claim[]): { kind: 'best' | 'tie' | 'immaterial'; text: string; title: string } {
  const d = (rk.detail || {}) as { tied_with_best?: string[]; best_is_material?: boolean }
  const tied = Array.isArray(d.tied_with_best) ? d.tied_with_best : []
  if (d.best_is_material !== false || tied.length < 2)
    return { kind: 'best', text: rk.rendered, title: `${rk.rendered} is lowest by more than the materiality threshold` }
  const vals = tied.map((s) => metricValues.find((c) => c.scenario_id === s && c.metric_id === rk.metric_id)?.value)
  const exact = vals.every((v) => typeof v === 'number') && vals.every((v) => v === vals[0])
  return exact
    ? { kind: 'tie', text: 'Tie', title: `${tied.join(', ')} have identical values` }
    : { kind: 'immaterial', text: 'No material difference', title: `${tied.join(', ')} differ by less than the materiality threshold; ${rk.rendered} is lowest only numerically` }
}

/** Phase 2A (Dec 21): the ranking this table may show. The engine ranks every metric it retrieves, but the table, like the
 * deterministic report, shows a ranking only for the quantity the request asked to rank (its objective). With no objective
 * there is none: no Lowest column and no highlighted value. */
export function requestedRanking(report: Report, claims: Claim[]): Claim | undefined {
  const objective = report.request?.objective?.metric
  return objective ? claims.find((c) => c.type === 'ranking' && c.metric_id === objective) : undefined
}

/** The sentence under the table's title: what is ranked here and what is not, in the same terms as the report. */
export function metricsTableNote(report: Report): string {
  const req = report.request!
  const objective = req.objective?.metric
  const base = 'Every value is a claim with provenance; click one to inspect its source. Lower is better for every metric shown.'
  if (!objective) return `${base} Nothing is ranked here: the question did not ask to rank the scenarios.`
  const scope = req.constraints.length > 0
    ? ' across all the scenarios shown, before any limit is applied; the answer above decides among those that meet the limits'
    : ' among the scenarios shown'
  return `${base} Only ${metricLabel(objective).toLowerCase()}, the quantity you asked to rank, is ranked${scope}. The other rows list values only.`
}

export function MetricsTable({ report, claims, openClaim }: { report: Report; claims: Claim[]; openClaim: OpenClaim }) {
  const req = report.request!
  const mv = claims.filter((c) => c.type === 'metric_value')
  const metrics = [...new Set(mv.map((c) => c.metric_id!))]
  const objective = req.objective?.metric
  const requested = requestedRanking(report, claims)
  const showLowest = Boolean(objective)
  const feasible = new Set(report.outcome?.feasible_set || [])
  const hasLimits = req.constraints.length > 0
  return (
    <Panel className="overflow-hidden" data-testid="metrics-table" data-ranked={objective || 'none'}>
      <header className="grid gap-1 px-5 pb-3 pt-5">
        <h3 className="text-lg font-semibold">All metrics for the tested scenarios</h3>
        <p className="text-sm text-muted" data-testid="metrics-table-note">{metricsTableNote(report)}</p>
      </header>
<p className="px-5 pb-2 text-xs text-muted sm:hidden">Swipe the table sideways to see every column.</p>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[14px]">
          <thead>
            <tr className="border-y border-line bg-sunken text-left text-[12px] text-ink-2">
              <th className="px-5 py-2 font-medium">Metric</th>
              {req.scenario_ids.map((s) => (
                <th key={s} className="px-4 py-2 text-right font-medium">
                  <span className="num font-semibold text-ink">{s}</span>
                  {hasLimits && !feasible.has(s) && <span className="ml-1.5 text-[11px] text-fail">fails a limit</span>}
                </th>
              ))}
              {showLowest && <th className="px-4 py-2 pl-6 font-medium" data-testid="lowest-header">Lowest</th>}
            </tr>
          </thead>
          <tbody>
            {metrics.map((m) => {
              const rk = m === objective ? requested : undefined
              return (
                <tr key={m} className={cx('border-b border-line last:border-b-0', m === objective && 'bg-accent-soft/60')}>
                  <th scope="row" className="min-w-[9rem] px-5 py-2 text-left font-medium">
                    {metricLabel(m)}
                    {m === objective && <Tag tone="accent" className="ml-2">objective</Tag>}
                  </th>
                  {req.scenario_ids.map((s) => {
                    const c = mv.find((x) => x.metric_id === m && x.scenario_id === s)
                    return (
                      <td key={s} className="px-4 py-2 text-right">
                        {c ? (
                          <button onClick={() => openClaim(c.claim_id)} data-lowest={rk?.rendered === s && lowestVerdict(rk, mv).kind === 'best' ? 'true' : undefined} className={cx('num whitespace-nowrap text-[13px] hover:text-accent hover:underline', rk?.rendered === s && lowestVerdict(rk, mv).kind === 'best' && 'font-semibold')}>
                            {c.rendered}
                          </button>
                        ) : '-'}
                      </td>
                    )
                  })}
                  {showLowest && <td className="px-4 py-2 pl-6">
                    {rk && (() => {
                      const v = lowestVerdict(rk, mv)
                      return (
                        <button
                          onClick={() => openClaim(rk.claim_id)}
                          data-testid={`lowest-${m}`}
                          data-verdict={v.kind}
                          title={v.title}
                          className={cx('whitespace-nowrap text-[13px] hover:text-accent', v.kind === 'best' ? 'num font-semibold text-ink' : 'text-ink-2')}
                        >
                          {v.text}
                        </button>
                      )
                    })()}
                  </td>}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </Panel>
  )
}

/* ---------------------------------------------------------------- verified explanation */
export function Explanation({ sections, claims, openClaim, verification, writer, kept, note }: { sections: TokenSection[]; claims: Claim[]; openClaim: OpenClaim; verification: Report['verification']; writer?: StageModelUsage; kept?: string[]; note?: string | null }) {
  const by = writer?.source === 'real_model' || writer?.source === 'real_model_unverified' ? `the AI model (${writer.model})` : writer?.source ? 'a deterministic template (no AI model)' : 'the explainer'
  const byId = new Map(claims.map((c) => [c.claim_id, c]))
  return (
    <Panel className="grid gap-5 p-6" data-testid="explanation">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-lg font-semibold">{kept ? 'Explanation, section by section' : 'Verified explanation'}</h3>
        {!kept && verification?.status === 'pass' && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-pass-line bg-pass-soft px-3 py-1 text-[13px] font-semibold text-pass">
            <SealCheck size={16} weight="fill" /> Passed V1 to V12 on attempt {verification.attempt}
          </span>
        )}
      </header>
      <p className="-mt-2 text-sm text-muted">
        <span data-testid="explanation-writer">Highlighted values are claims inserted by code. {kept ? `${note ?? `${kept.length} of the ${sections.length} sections below ${kept.length === 1 ? 'is' : 'are'} shown as the AI model wrote ${kept.length === 1 ? 'it' : 'them'}; the rest is fixed text.`} The text below passed all checks as a whole.` : `The words around them were written by ${by}.`}</span> Click any value for its provenance.
      </p>
      {sections.map((s) => (
        <section key={s.id} className="grid gap-2">
          <h4 className="text-[15px] font-semibold text-ink-2">{s.title}{kept && <span className="ml-2 text-[13px] font-normal text-muted" data-testid="section-writer">{kept.includes(s.id) ? 'AI model' : 'fixed text'}</span>}</h4>
          <div className="grid gap-2 text-[16px] leading-relaxed">
            {s.segments.map((seg, i) => (
              <p key={i}>
                {seg.parts.map((p, k) =>
                  p.t === 'text' ? (
                    <span key={k}>{p.v}</span>
                  ) : p.t === 'outcome' ? (
                    <span key={k} className="font-medium">{p.v}</span>
                  ) : (
                    <button
                      key={k}
                      data-testid="claim-chip"
                      onClick={() => openClaim(p.id)}
                      title={`${p.id}${byId.get(p.id) ? `: ${byId.get(p.id)!.type}` : ''}`}
                      className={cx(
                        'num mx-0.5 inline-flex items-baseline gap-1 rounded-[6px] border px-1.5 text-[14px] font-semibold',
                        byId.get(p.id)?.type === 'sensitivity' ? 'border-sens-line bg-sens-soft text-sens' : 'border-accent/25 bg-accent-soft text-accent-ink hover:border-accent',
                      )}
                    >
                      {p.v}
                      <sub className="text-[10px] font-medium opacity-70">{p.id}</sub>
                    </button>
                  ),
                )}
              </p>
            ))}
          </div>
        </section>
      ))}
    </Panel>
  )
}

/* ---------------------------------------------------------------- verification */
export function VerificationCard({ report }: { report: Report }) {
  const v = report.verification
  if (!v) return null
  return (
    <Panel className="grid gap-4 p-5" data-testid="verification">
      <header className="flex items-center gap-2">
        {v.status === 'pass' ? <SealCheck size={22} weight="fill" className="text-pass" /> : <ShieldWarning size={22} weight="fill" className="text-fail" />}
        <h3 className="text-lg font-semibold">Deterministic verifier</h3>
      </header>
      <dl className="grid grid-cols-3 gap-3 text-center">
        <div className="rounded-[var(--radius-control)] bg-sunken px-2 py-3">
          <dt className="text-xs text-muted">Checks passed</dt>
          <dd className="num text-xl font-semibold">{v.checks.filter((c) => c.status === 'pass').length}/{v.checks.length}</dd>
        </div>
        <div className="rounded-[var(--radius-control)] bg-sunken px-2 py-3">
          <dt className="text-xs text-muted">Placeholders</dt>
          <dd className="num text-xl font-semibold">{v.placeholders_checked}</dd>
        </div>
        <div className="rounded-[var(--radius-control)] bg-sunken px-2 py-3">
          <dt className="text-xs text-muted">Assertions</dt>
          <dd className="num text-xl font-semibold">{v.assertions_checked}</dd>
        </div>
      </dl>
      <ul className="grid gap-1.5">
        {v.checks.map((c) => (
          <li key={c.rule} className="grid grid-cols-[18px_36px_minmax(0,1fr)] items-start gap-1.5 text-[13px]">
            {c.status === 'pass' ? <CheckCircle size={16} weight="fill" className="mt-px text-pass" /> : <XCircle size={16} weight="fill" className="mt-px text-fail" />}
            <span className="num font-semibold">{c.rule}</span>
            <span className="text-ink-2">{VERIFIER_RULES[c.rule]}</span>
          </li>
        ))}
      </ul>
      {v.status === 'pass' && report.explain_attempt > 1 && <p className="text-xs text-sens">The explanation needed {report.explain_attempt - 1} repair round(s) before passing.</p>}
      {v.status !== 'pass' && <p className="text-xs text-fail">The explanation failed the verifier on all {report.explain_attempt} attempt(s), so it is not shown as written. These checks are for its last attempt.{report.explanation_parts ? ' The text shown instead passes all of them.' : ''} The results and the deterministic report come from code.</p>}
    </Panel>
  )
}

/* ---------------------------------------------------------------- unsupported */
export function RejectedView({ report }: { report: Report }) {
  const u = report.request?.unsupported || report.interpreted?.unsupported || []
  return (
    <section className="enter overflow-hidden rounded-[var(--radius-panel)] border-2 border-line-strong bg-surface" data-testid="rejected">
      <div className="grid gap-4 p-5 sm:grid-cols-[auto_minmax(0,1fr)] sm:p-6">
        <Prohibit size={40} weight="bold" aria-hidden className="hidden text-fail sm:block" />
        <div className="grid gap-2">
          <span className="text-xs font-semibold uppercase tracking-[0.08em] text-fail" title="Outcome code REJECTED_UNSUPPORTED">Outside what was simulated</span>
          <h2 className="text-balance text-[24px] font-semibold leading-tight tracking-tight sm:text-[28px]">This question is outside what was simulated. Nothing was computed.</h2>
          <p className="text-[17px] text-ink-2">ProcessGuard answers only from stored BSM2 results for three aeration scenarios. It does not simulate, interpolate, or judge real-plant safety.</p>
        </div>
      </div>
      <ul className="grid gap-3 border-t border-line bg-sunken p-5 sm:p-6">
        {u.map((x, i) => (
          <li key={i} className="grid gap-1.5 sm:grid-cols-[180px_minmax(0,1fr)] sm:gap-4" data-testid="unsupported-reason">
            <span data-code={x.code} title={x.code}><Tag>{UNSUPPORTED_LABEL[x.code] ?? x.code}</Tag></span>
            <span className="grid gap-1">
              <span className="text-[15px]">You asked: <q className="font-medium">{x.source_span}</q></span>
              <span className="text-[15px] text-ink-2">{x.explanation}</span>
            </span>
          </li>
        ))}
      </ul>
      <p className="px-5 py-4 text-sm text-muted sm:px-6">Try instead: compare the three tested scenarios, or set limits on violation durations, EQI, OCI or energy.</p>
    </section>
  )
}

/* ---------------------------------------------------------------- provenance drawer */
export function ProvenanceDrawer({ claim, onClose, configId, configOrigin, uploaded }: { claim: Claim | null; onClose: () => void; configId?: string; configOrigin?: string; uploaded?: boolean }) {
  const [showRaw, setShowRaw] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  const close = useRef(onClose)
  useEffect(() => { close.current = onClose })
  const open = claim !== null
  // While it is open the keyboard stays in it; Escape closes it; then the focus is back on the number it was opened from
  useEffect(() => {
    if (!open) return
    const from = document.activeElement as HTMLElement | null
    const inside = () => [...(box.current?.querySelectorAll<HTMLElement>('button:not([tabindex="-1"]), a[href], [tabindex="0"]') ?? [])]
    inside()[0]?.focus()
    const k = (e: KeyboardEvent) => {
      if (e.key === 'Escape') return close.current()
      if (e.key !== 'Tab') return
      const all = inside()
      const at = all.indexOf(document.activeElement as HTMLElement)
      if (at < 0 || (e.shiftKey ? at === 0 : at === all.length - 1)) {
        e.preventDefault()
        all[e.shiftKey ? all.length - 1 : 0]?.focus()
      }
    }
    window.addEventListener('keydown', k)
    return () => {
      window.removeEventListener('keydown', k)
      if (from?.isConnected) from.focus()
    }
  }, [open])
  if (!claim) return null
  const row = (label: string, v: React.ReactNode) => (
    <div className="grid gap-1 py-2 sm:grid-cols-[132px_minmax(0,1fr)] sm:gap-3">
      <dt className="text-[13px] text-muted">{label}</dt>
      <dd className="min-w-0 text-[14px]">{v}</dd>
    </div>
  )
  const w = claim.evaluation_window
  return (
    <div ref={box} className="fixed inset-0 z-30" role="dialog" aria-modal="true" aria-labelledby="provenance-title">
      <button className="absolute inset-0 bg-overlay" aria-hidden="true" tabIndex={-1} onClick={onClose} />
      <aside className="enter absolute right-0 top-0 grid h-full w-[min(560px,100vw)] grid-rows-[auto_minmax(0,1fr)] border-l border-line bg-surface shadow-[0_0_40px_rgba(17,24,32,0.15)]" data-testid="provenance">
        <header className="flex items-start justify-between gap-4 border-b border-line p-5">
          <div className="grid gap-1">
            <span className="text-[13px] text-muted">Claim provenance</span>
            <h3 id="provenance-title" className="flex items-center gap-2 text-xl font-semibold">
              <span className="sr-only">Provenance of claim</span>
              <span className="num">{claim.claim_id}</span>
              <Tag>{claim.type}</Tag>
            </h3>
          </div>
          <button onClick={onClose} className="grid size-9 place-items-center rounded-[var(--radius-control)] hover:bg-sunken" aria-label="Close provenance">
            <X size={18} />
          </button>
        </header>
        <div className="overflow-y-auto p-5" tabIndex={0} role="region" aria-label="Details of this claim">
          <div className="mb-4 grid gap-1 rounded-[var(--radius-control)] bg-sunken p-4">
            <span className="text-[13px] text-muted">Displayed as</span>
            <span className="num text-2xl font-semibold" data-testid="prov-rendered">{claim.rendered}</span>
            {claim.constraint && (
              <span className="mt-1 flex items-center gap-2 text-sm">
                <Verdict verdict={claim.constraint.verdict} /> {OP_LABEL[claim.constraint.operator]} <Mono>{claim.constraint.rendered_threshold}</Mono>
                <span className="text-muted">decided on the unrounded value</span>
              </span>
            )}
          </div>
          <dl className="divide-y divide-line">
            {row('Unrounded value', <Mono className="break-all" >{JSON.stringify(claim.value)}</Mono>)}
            {claim.scenario_id && row('Scenario', <span><Mono>{claim.scenario_id}</Mono> {SCENARIO_INFO[claim.scenario_id]}</span>)}
            {claim.metric_id && row('Metric', <span>{metricLabel(claim.metric_id)} <Mono className="text-muted">{claim.metric_id}</Mono></span>)}
            {row('Configuration', <span>{configInfo(claim.config_id, uploaded)?.title || claim.config_id}{claim.config_id === configId && configOrigin ? <span className="block text-xs text-muted" data-testid="drawer-config-origin">{CONFIG_ORIGIN_LABEL[configOrigin] || CONFIG_ORIGIN_LABEL.unrecorded}</span> : null}</span>)}
            {row('Routing, timestep', <span>{claim.routing}, {claim.timestep_min} min</span>)}
            {w && row('Evaluation window', <span>day {w.start_d} to day {w.end_d} ({w.span_d} days)</span>)}
            {row('Source file', <Mono className="break-all">{claim.source_file}</Mono>)}
            {row('Source SHA-256', <Mono className="break-all">{claim.source_sha256}</Mono>)}
            {row('JSON paths', <ul className="grid gap-0.5">{claim.json_paths.map((p, i) => <li key={i}><Mono className="break-all">{p}</Mono></li>)}</ul>)}
            {claim.run_ids.length > 0 && row('Simulation runs', <ul className="grid gap-0.5">{claim.run_ids.map((r, i) => <li key={i}><Mono>{r}</Mono> <Mono className="text-muted">{shortHash(claim.run_artifact_sha256s[i], 12)}</Mono></li>)}</ul>)}
            {claim.hash_recorded?.length > 0 && row('Hash recorded in', <ul className="grid gap-0.5">{claim.hash_recorded.map((h, i) => <li key={i}><Mono className="break-all">{h}</Mono></li>)}</ul>)}
            {claim.derived_from && row('Derived from', <span><Mono>{claim.derived_from.formula}</Mono></span>)}
            {claim.sensitivity.result_stability && row('Stability', claim.sensitivity.result_stability.startsWith('SENSITIVE') ? <SensTag>{STABILITY_LABEL[claim.sensitivity.result_stability]}</SensTag> : <span>{STABILITY_LABEL[claim.sensitivity.result_stability] || claim.sensitivity.result_stability}</span>)}
            {claim.result_ref && row('Tool result', <Mono>{claim.result_ref}</Mono>)}
          </dl>
          <button onClick={() => setShowRaw(!showRaw)} aria-expanded={showRaw} className="mt-4 text-sm font-medium text-accent hover:underline">{showRaw ? 'Hide' : 'Show'} raw claim JSON</button>
          {showRaw && <pre className="num mt-2 max-h-[360px] overflow-auto rounded-[var(--radius-control)] bg-sunken p-3 text-[12px] leading-relaxed">{JSON.stringify(claim, null, 2)}</pre>}
        </div>
      </aside>
    </div>
  )
}
