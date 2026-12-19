import { CheckCircle, Prohibit, SealCheck, ShieldWarning, Trophy, Warning, WarningOctagon, X, XCircle } from '@phosphor-icons/react'
import { useEffect, useState } from 'react'
import type { BoundedComparison, Claim, Report, TokenSection } from '../api'
import { CONFIG_INFO, CONFIG_ORIGIN_LABEL, FLAG_LABEL, METRIC_SHORT, OP_LABEL, OUTCOME_INFO, SCENARIO_INFO, STABILITY_LABEL, metricLabel } from '../labels'
import { Mono, Panel, SensTag, Tag, Verdict, cx, shortHash } from '../ui'

export type OpenClaim = (id: string) => void

const VERIFIER_RULES: Record<string, string> = {
  V1: 'Explanation matches the required schema',
  V2: 'Every placeholder points to a real claim and field',
  V3: 'Every cited claim has complete provenance',
  V4: 'Every assertion matches the computed result',
  V5: 'No recommendation the outcome does not allow',
  V6: 'Pass and fail statements cite matching claims',
  V7: 'Every limit, scenario and sensitivity flag is covered',
  V8: 'No free numbers outside claim placeholders',
  V9: 'No forbidden vocabulary',
  V10: 'All claims share the analysis configuration',
  V11: 'No claims about untested settings, real plants, safety or money',
}

/* ---------------------------------------------------------------- outcome banner */
export function OutcomeBanner({ report, claims, openClaim }: { report: Report; claims: Claim[]; openClaim: OpenClaim }) {
  const o = report.outcome!
  const info = OUTCOME_INFO[o.cls]
  const outcomeClaim = claims.find((c) => c.type === 'outcome')
  const sensitive = o.flags.filter((f) => f.code.startsWith('SENSITIVE'))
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
      <div className="grid grid-cols-[auto_minmax(0,1fr)] items-start gap-4 p-6">
        <Icon size={40} weight="fill" className={cx(info.tone === 'fail' ? 'text-fail' : info.tone === 'pass' ? 'text-pass' : 'text-accent')} />
        <div className="grid gap-2">
          <div className="flex flex-wrap items-center gap-3">
            <span className={cx('num text-sm font-bold tracking-wide', info.tone === 'fail' ? 'text-fail' : info.tone === 'pass' ? 'text-pass' : 'text-accent-ink')}>{o.cls}</span>
            {outcomeClaim && (
              <button onClick={() => openClaim(outcomeClaim.claim_id)} className="num rounded-full border border-current/20 px-2 py-0.5 text-[11px] text-ink-2 hover:bg-surface">
                {outcomeClaim.claim_id}
              </button>
            )}
          </div>
          <h2 className={cx('text-[28px] font-semibold leading-tight tracking-tight', info.tone === 'fail' ? 'text-fail' : 'text-ink')}>{info.title}</h2>
          <p className="text-[17px] text-ink-2" data-testid="outcome-headline">{o.headline}</p>
          {o.comparison && <BoundedComparisonPanel c={o.comparison} openClaim={openClaim} />}
          {!o.comparison && (o.best || o.closest_under_priority) && (
            <p className="flex items-center gap-2 text-[15px] text-ink">
              <Trophy size={18} weight="fill" className="text-accent" />
              {o.best ? <>Best on your objective: <b className="num">{o.best}</b> ({SCENARIO_INFO[o.best]})</> : <>Closest under your priority: <b className="num">{o.closest_under_priority}</b></>}
            </p>
          )}
        </div>
      </div>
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

function BoundedComparisonPanel({ c, openClaim }: { c: BoundedComparison; openClaim: OpenClaim }) {
  const refs = c.claim_refs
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
      <header className="flex items-end justify-between gap-4 px-5 pb-3 pt-5">
        <div className="grid gap-1">
          <h3 className="text-lg font-semibold">Your limits, scenario by scenario</h3>
          <p className="text-sm text-muted">PASS and FAIL are decided on unrounded values. Extra decimals appear when a value is close to its limit.</p>
        </div>
        <span className="shrink-0 text-right text-sm text-muted">
          {CONFIG_INFO[req.config_id].title}
          {req.config_origin === 'default' && <span className="block text-xs" data-testid="matrix-config-origin">{CONFIG_ORIGIN_LABEL.default}</span>}
        </span>
      </header>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[15px]">
          <thead>
            <tr className="border-y border-line bg-sunken text-left text-[13px] text-ink-2">
              <th className="px-5 py-2.5 font-medium">Limit</th>
              {scen.map((s) => (
                <th key={s} className="px-4 py-2.5 font-medium">
                  <span className="num font-semibold text-ink">{s}</span> <span className="text-muted">{SCENARIO_INFO[s]}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {req.constraints.map((c, i) => (
              <tr key={i} className="border-b border-line align-top last:border-b-0">
                <th scope="row" className="px-5 py-4 text-left font-medium">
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
                          <span className="num text-[17px] font-semibold group-hover:underline">{cl.rendered}</span>
                        </span>
                        <span className="num text-[13px] text-muted">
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
  const keys = ['A', 'B', 'C', 'D']
  return (
    <Panel className={cx('overflow-hidden', anySensitive && 'border-2 border-sens-line')} data-testid="sensitivity-panel">
      <header className={cx('grid gap-1 px-5 pb-3 pt-5', anySensitive && 'bg-sens-soft')}>
        <h3 className="flex items-center gap-2 text-lg font-semibold">
          {anySensitive ? <Warning size={20} weight="fill" className="text-sens" /> : <CheckCircle size={20} weight="fill" className="text-pass" />}
          Does the answer hold across all four tested configurations?
        </h3>
        <p className="text-sm text-ink-2">
          {anySensitive
            ? 'No. At least one PASS or FAIL changes with the simulation timestep or the storm-bypass routing.'
            : 'Yes. Every PASS and FAIL is the same in all four configurations.'}
        </p>
      </header>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[14px]">
          <thead>
            <tr className="border-y border-line bg-sunken text-left text-[12px] text-ink-2">
              <th className="px-5 py-2 font-medium">Scenario and limit</th>
              {keys.map((k) => (
                <th key={k} className={cx('px-3 py-2 font-medium', CONFIG_INFO[req.config_id].key === k && 'bg-accent-soft text-accent-ink')}>
                  <b className="num">{k}</b> {Object.values(CONFIG_INFO).find((c) => c.key === k)?.short}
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
                  <th scope="row" className="px-5 py-2.5 text-left font-medium">
                    <span className="num">{c.scenario_id}</span> <span className="text-ink-2">{METRIC_SHORT[c.metric_id || ''] || c.metric_id}</span>
                    <button onClick={() => openClaim(c.claim_id)} className="num ml-2 text-[11px] text-muted hover:text-accent">{c.claim_id}</button>
                  </th>
                  {keys.map((k) => {
                    const d = c.sensitivity.per_config_display?.[k]
                    return (
                      <td key={k} className={cx('px-3 py-2.5', CONFIG_INFO[req.config_id].key === k && 'bg-accent-soft/50')} data-testid={`sens-${c.scenario_id}-${k}`}>
                        {d ? (
                          <span className="inline-flex items-center gap-2">
                            <Verdict verdict={d.verdict} size="sm" />
                            <Mono>{d.observed}</Mono>
                          </span>
                        ) : '-'}
                      </td>
                    )
                  })}
                  <td className="px-3 py-2.5">{sens ? <SensTag>{FLAG_LABEL[stab] || stab}</SensTag> : <span className="text-[13px] text-pass">Stable</span>}</td>
                </tr>
              )
            })}
            {byCfg && (
              <tr className="bg-sunken">
                <th scope="row" className="px-5 py-2.5 text-left text-[13px] font-semibold">Scenarios meeting all limits</th>
                {keys.map((k) => (
                  <td key={k} className="num px-3 py-2.5 text-[13px] font-semibold" data-testid={`feasible-${k}`}>
                    {byCfg[k]?.length ? byCfg[k].join(', ') : <span className="text-fail">none</span>}
                  </td>
                ))}
                <td className="px-3 py-2.5 text-[13px] text-muted">{STABILITY_LABEL[feas?.sensitivity.result_stability || ''] || ''}</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <p className="px-5 py-3 text-xs text-muted">
        A and B use the MATLAB reference storm-bypass routing; C and D use the package routing. A and C step every minute; B and D every 15 minutes. Values are the stored results of each configuration, never interpolated.
      </p>
    </Panel>
  )
}

/* ---------------------------------------------------------------- metrics comparison */
export function MetricsTable({ report, claims, openClaim }: { report: Report; claims: Claim[]; openClaim: OpenClaim }) {
  const req = report.request!
  const mv = claims.filter((c) => c.type === 'metric_value')
  const metrics = [...new Set(mv.map((c) => c.metric_id!))]
  const ranking = claims.filter((c) => c.type === 'ranking')
  const objective = req.objective?.metric
  const feasible = new Set(report.outcome?.feasible_set || [])
  const hasLimits = req.constraints.length > 0
  return (
    <Panel className="overflow-hidden" data-testid="metrics-table">
      <header className="grid gap-1 px-5 pb-3 pt-5">
        <h3 className="text-lg font-semibold">All metrics for the tested scenarios</h3>
        <p className="text-sm text-muted">Every value is a claim with provenance. Lowest is best for every metric shown. Click a value to inspect its source.</p>
      </header>
      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-[14px]">
          <thead>
            <tr className="border-y border-line bg-sunken text-left text-[12px] text-ink-2">
              <th className="px-5 py-2 font-medium">Metric</th>
              {req.scenario_ids.map((s) => (
                <th key={s} className="px-4 py-2 font-medium">
                  <span className="num font-semibold text-ink">{s}</span>
                  {hasLimits && !feasible.has(s) && <span className="ml-1.5 text-[11px] text-fail">fails a limit</span>}
                </th>
              ))}
              <th className="px-4 py-2 font-medium">Lowest</th>
            </tr>
          </thead>
          <tbody>
            {metrics.map((m) => {
              const rk = ranking.find((r) => r.metric_id === m)
              return (
                <tr key={m} className={cx('border-b border-line last:border-b-0', m === objective && 'bg-accent-soft/60')}>
                  <th scope="row" className="px-5 py-2 text-left font-medium">
                    {metricLabel(m)}
                    {m === objective && <Tag tone="accent" className="ml-2">objective</Tag>}
                  </th>
                  {req.scenario_ids.map((s) => {
                    const c = mv.find((x) => x.metric_id === m && x.scenario_id === s)
                    return (
                      <td key={s} className="px-4 py-2">
                        {c ? (
                          <button onClick={() => openClaim(c.claim_id)} className={cx('num text-[13px] hover:text-accent hover:underline', rk?.rendered === s && 'font-semibold')}>
                            {c.rendered}
                          </button>
                        ) : '-'}
                      </td>
                    )
                  })}
                  <td className="px-4 py-2">
                    {rk && (
                      <button onClick={() => openClaim(rk.claim_id)} className="num text-[13px] font-semibold text-ink hover:text-accent">
                        {rk.rendered}
                      </button>
                    )}
                  </td>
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
export function Explanation({ sections, claims, openClaim, verification }: { sections: TokenSection[]; claims: Claim[]; openClaim: OpenClaim; verification: Report['verification'] }) {
  const byId = new Map(claims.map((c) => [c.claim_id, c]))
  return (
    <Panel className="grid gap-5 p-6" data-testid="explanation">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="text-lg font-semibold">Verified explanation</h3>
        {verification?.status === 'pass' && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-pass-line bg-pass-soft px-3 py-1 text-[13px] font-semibold text-pass">
            <SealCheck size={16} weight="fill" /> Passed V1 to V11 on attempt {verification.attempt}
          </span>
        )}
      </header>
      <p className="-mt-2 text-sm text-muted">
        Highlighted values are claims inserted by code. The explainer wrote only the words around them. Click any value for its provenance.
      </p>
      {sections.map((s) => (
        <section key={s.id} className="grid gap-2">
          <h4 className="text-[15px] font-semibold text-ink-2">{s.title}</h4>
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
      {report.explain_attempt > 1 && <p className="text-xs text-sens">The explanation needed {report.explain_attempt - 1} repair round(s) before passing.</p>}
    </Panel>
  )
}

/* ---------------------------------------------------------------- unsupported */
export function RejectedView({ report }: { report: Report }) {
  const u = report.request?.unsupported || report.interpreted?.unsupported || []
  return (
    <section className="enter overflow-hidden rounded-[var(--radius-panel)] border-2 border-ink-2 bg-surface" data-testid="rejected">
      <div className="grid grid-cols-[auto_minmax(0,1fr)] gap-4 p-6">
        <Prohibit size={40} weight="bold" className="text-fail" />
        <div className="grid gap-2">
          <span className="num text-sm font-bold tracking-wide text-fail">REJECTED_UNSUPPORTED</span>
          <h2 className="text-[28px] font-semibold leading-tight tracking-tight">This question is outside what was simulated. Nothing was computed.</h2>
          <p className="text-[17px] text-ink-2">ProcessGuard answers only from stored BSM2 results for three aeration scenarios. It does not simulate, interpolate, or judge real-plant safety.</p>
        </div>
      </div>
      <ul className="grid gap-3 border-t border-line bg-sunken p-6">
        {u.map((x, i) => (
          <li key={i} className="grid grid-cols-[180px_minmax(0,1fr)] gap-4" data-testid="unsupported-reason">
            <span><Tag>{x.code}</Tag></span>
            <span className="grid gap-1">
              <span className="text-[15px]">You asked: <q className="font-medium">{x.source_span}</q></span>
              <span className="text-[15px] text-ink-2">{x.explanation}</span>
            </span>
          </li>
        ))}
      </ul>
      <p className="px-6 py-4 text-sm text-muted">Try instead: compare the three tested scenarios, or set limits on violation durations, EQI, OCI or energy.</p>
    </section>
  )
}

/* ---------------------------------------------------------------- provenance drawer */
export function ProvenanceDrawer({ claim, onClose, configId, configOrigin }: { claim: Claim | null; onClose: () => void; configId?: string; configOrigin?: string }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', k)
    return () => window.removeEventListener('keydown', k)
  }, [onClose])
  const [showRaw, setShowRaw] = useState(false)
  if (!claim) return null
  const row = (label: string, v: React.ReactNode) => (
    <div className="grid grid-cols-[132px_minmax(0,1fr)] gap-3 py-2">
      <dt className="text-[13px] text-muted">{label}</dt>
      <dd className="min-w-0 text-[14px]">{v}</dd>
    </div>
  )
  const w = claim.evaluation_window
  return (
    <div className="fixed inset-0 z-30" role="dialog" aria-modal="true" aria-label={`Provenance of claim ${claim.claim_id}`}>
      <button className="absolute inset-0 bg-ink/25" aria-label="Close" onClick={onClose} />
      <aside className="enter absolute right-0 top-0 grid h-full w-[min(560px,100vw)] grid-rows-[auto_minmax(0,1fr)] border-l border-line bg-surface shadow-[0_0_40px_rgba(17,24,32,0.15)]" data-testid="provenance">
        <header className="flex items-start justify-between gap-4 border-b border-line p-5">
          <div className="grid gap-1">
            <span className="text-[13px] text-muted">Claim provenance</span>
            <h3 className="flex items-center gap-2 text-xl font-semibold">
              <span className="num">{claim.claim_id}</span>
              <Tag>{claim.type}</Tag>
            </h3>
          </div>
          <button onClick={onClose} className="grid size-9 place-items-center rounded-[var(--radius-control)] hover:bg-sunken" aria-label="Close provenance">
            <X size={18} />
          </button>
        </header>
        <div className="overflow-y-auto p-5">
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
            {row('Configuration', <span>{CONFIG_INFO[claim.config_id]?.title || claim.config_id}{claim.config_id === configId && configOrigin ? <span className="block text-xs text-muted" data-testid="drawer-config-origin">{CONFIG_ORIGIN_LABEL[configOrigin] || CONFIG_ORIGIN_LABEL.unrecorded}</span> : null}</span>)}
            {row('Routing, timestep', <span>{claim.routing}, {claim.timestep_min} min</span>)}
            {w && row('Evaluation window', <span>day {w.start_d} to day {w.end_d} ({w.span_d} days)</span>)}
            {row('Source file', <Mono className="break-all">{claim.source_file}</Mono>)}
            {row('Source SHA-256', <Mono className="break-all">{claim.source_sha256}</Mono>)}
            {row('JSON paths', <ul className="grid gap-0.5">{claim.json_paths.map((p) => <li key={p}><Mono className="break-all">{p}</Mono></li>)}</ul>)}
            {claim.run_ids.length > 0 && row('Simulation runs', <ul className="grid gap-0.5">{claim.run_ids.map((r, i) => <li key={r}><Mono>{r}</Mono> <Mono className="text-muted">{shortHash(claim.run_artifact_sha256s[i], 12)}</Mono></li>)}</ul>)}
            {claim.hash_recorded?.length > 0 && row('Hash recorded in', <ul className="grid gap-0.5">{claim.hash_recorded.map((h) => <li key={h}><Mono className="break-all">{h}</Mono></li>)}</ul>)}
            {claim.derived_from && row('Derived from', <span><Mono>{claim.derived_from.formula}</Mono></span>)}
            {claim.sensitivity.result_stability && row('Stability', claim.sensitivity.result_stability.startsWith('SENSITIVE') ? <SensTag>{STABILITY_LABEL[claim.sensitivity.result_stability]}</SensTag> : <span>{STABILITY_LABEL[claim.sensitivity.result_stability] || claim.sensitivity.result_stability}</span>)}
            {claim.result_ref && row('Tool result', <Mono>{claim.result_ref}</Mono>)}
          </dl>
          <button onClick={() => setShowRaw(!showRaw)} className="mt-4 text-sm font-medium text-accent hover:underline">{showRaw ? 'Hide' : 'Show'} raw claim JSON</button>
          {showRaw && <pre className="num mt-2 max-h-[360px] overflow-auto rounded-[var(--radius-control)] bg-sunken p-3 text-[12px] leading-relaxed">{JSON.stringify(claim, null, 2)}</pre>}
        </div>
      </aside>
    </div>
  )
}
