import type { CatalogInfo, OpenClause } from '../api'
import { OP_LABEL, OP_WORDS, metricOption } from '../labels'
import { cx } from '../ui'
import { MetricOptions, inputCls, unitOf } from './Builder'

export interface Decision { action?: 'limit' | 'goal' | 'exclude'; metric: string; operator: string; value: string }
export type Decisions = Record<string, Decision>

const START: Decision = { metric: 'viol_days_SNH', operator: '<=', value: '' }
const CHOICES = [
  { action: 'limit', label: 'Set it as a limit' },
  { action: 'goal', label: 'Make it the goal' },
  { action: 'exclude', label: 'Leave it out' },
] as const

/** The decisions in the form the server reads, or the reason one of them is not finished. */
export function clauseAnswer(d: Decisions): { clauses?: Record<string, unknown>; error?: string } {
  const out: Record<string, unknown> = {}
  for (const [id, x] of Object.entries(d)) {
    if (!x.action) continue
    if (x.action === 'limit') {
      if (x.value.trim() === '' || !Number.isFinite(Number(x.value))) return { error: 'Give a number for each part you set as a limit.' }
      out[id] = { action: 'limit', constraint: { metric: x.metric, operator: x.operator, value: Number(x.value) } }
    } else out[id] = x.action === 'goal' ? { action: 'goal', metric: x.metric } : { action: 'exclude' }
  }
  return Object.keys(out).length ? { clauses: out } : {}
}

/**
 * A limit that can mean several stored quantities (a concentration that names no statistic, a "frequency" of violations): pick one of them
 * for the limit as written, or leave the part out. With none to pick (a time of day, a season, days in a row) it can only be left out, and
 * the reason is said. Nothing is preselected. A concentration the catalog does not give in g/m3 (the same as mg/L) is not offered.
 */
function SummaryChoice({ limit, why, decision, onChange, catalog }: {
  limit: NonNullable<OpenClause['limit']>; why: string; decision?: Decision; onChange: (d: Decision) => void; catalog: CatalogInfo | null
}) {
  const count = limit.unit === 'count'
  const options = limit.options.filter((o) => {
    const unit = catalog?.metrics.find((m) => m.id === o)?.unit
    return count ? unit !== undefined && unit !== 'g/m3' : unit === 'g/m3'
  })
  const card = (on: boolean) => cx('grid content-start gap-1 rounded-[var(--radius-control)] border p-3 text-left', on ? 'border-accent bg-accent-soft' : 'border-line-strong hover:border-ink-2')
  const leftOut = decision?.action === 'exclude'
  return (
    <div className="grid min-w-0 gap-2">
      <p className="text-sm text-ink-2">
        {options.length ? <>A run passes when it is <b className="num">{OP_WORDS[limit.operator]} {limit.value}{count ? '' : ` ${limit.unit}`}</b>. Check it against:</> : <><b>This part cannot be checked as written, so it can only be left out here.</b> {why}</>}
      </p>
      <div className="grid gap-2 sm:grid-cols-3" role="radiogroup" aria-label={options.length ? 'Stored summary to check' : 'What to do with this part'}>
        {options.map((o) => {
          const label = metricOption(o, catalog?.metrics)
          const on = decision?.action === 'limit' && decision.metric === o
          return (
            <button key={o} type="button" role="radio" aria-checked={on} data-testid={`summary-${o}`} className={card(on)}
              onClick={() => onChange({ action: 'limit', metric: o, operator: limit.operator, value: String(limit.value) })}>
              <span className="text-[15px] font-semibold">{label.title}</span>
              <span className="text-[13px] text-ink-2">{label.body}</span>
            </button>
          )
        })}
        <button type="button" role="radio" aria-checked={leftOut} data-testid="part-exclude" className={card(leftOut)}
          onClick={() => onChange({ ...START, action: 'exclude' })}>
          <span className="text-[15px] font-semibold">Leave it out</span>
          <span className="text-[13px] text-ink-2">{options.length ? 'This limit is not checked.' : 'This condition is not checked.'}</span>
        </button>
      </div>
      {!count && options.length > 0 && <p className="text-sm text-muted">Screening a modeled summary does not establish permit compliance.</p>}
    </div>
  )
}

/** One card for each part of the question that is still open. A part closes only by a decision about that part. */
export function OpenParts({ parts, value, onChange, catalog }: {
  parts: OpenClause[]; value: Decisions; onChange: (d: Decisions) => void; catalog: CatalogInfo | null
}) {
  if (!parts.length) return null
  const leaving = parts.some((p) => value[p.id]?.action === 'exclude')
  return (
    <div className="grid min-w-0 gap-3" data-testid="open-parts">
      <p className="text-sm text-ink-2">
        {parts.length === 1 ? 'This part of your question is' : 'These parts of your question are'} still open. Nothing is computed until you settle {parts.length === 1 ? 'it' : 'each one'}.
      </p>
      {parts.map((p) => {
        const d = value[p.id] || START
        const set = (patch: Partial<Decision>) => onChange({ ...value, [p.id]: { ...d, ...patch } })
        return (
          <fieldset key={p.id} className="grid min-w-0 gap-3 rounded-[var(--radius-control)] border border-sens-line p-3" data-testid="open-part" data-clause={p.id}>
            <legend className="px-1 text-[15px] font-medium"><q>{p.text || p.question}</q></legend>
            {p.limit && <SummaryChoice limit={p.limit} why={p.question} decision={value[p.id]} onChange={(next) => onChange({ ...value, [p.id]: next })} catalog={catalog} />}
            {!p.limit && <div className="flex flex-wrap gap-2">
              {CHOICES.map((c) => (
                <button
                  key={c.action}
                  type="button"
                  aria-pressed={d.action === c.action}
                  data-testid={`part-${c.action}`}
                  onClick={() => set({ action: d.action === c.action ? undefined : c.action })}
                  className={cx('rounded-full border px-3 py-1.5 text-sm', d.action === c.action ? 'border-accent bg-accent-soft text-accent-ink' : 'border-line-strong text-ink-2')}
                >
                  {c.label}
                </button>
              ))}
            </div>}
            {!p.limit && (d.action === 'limit' || d.action === 'goal') && (
              <div className="grid min-w-0 grid-cols-[88px_minmax(0,1fr)_auto] items-center gap-2 sm:grid-cols-[minmax(0,1fr)_88px_120px_64px]">
                <select aria-label="Metric for this part" className={cx(inputCls, 'col-span-3 sm:col-span-1')} value={d.metric} onChange={(e) => set({ metric: e.target.value })}>
                  <MetricOptions catalog={catalog} />
                </select>
                {d.action === 'limit' && (
                  <>
                    <select aria-label="Comparison for this part" className={inputCls} value={d.operator} onChange={(e) => set({ operator: e.target.value })}>
                      {['<', '<=', '>', '>='].map((o) => <option key={o} value={o}>{OP_LABEL[o]}</option>)}
                    </select>
                    <input aria-label="Value for this part" inputMode="decimal" className={cx(inputCls, 'num')} value={d.value} onChange={(e) => set({ value: e.target.value })} />
                    <span className="text-sm text-muted">{unitOf(d.metric)}</span>
                  </>
                )}
              </div>
            )}
          </fieldset>
        )
      })}
      {leaving && (
        <p className="text-sm font-medium text-sens" data-testid="partial-warning">
          The answer will be marked as partial: it will name what you left out and will not say that your whole question was answered.
        </p>
      )}
    </div>
  )
}
