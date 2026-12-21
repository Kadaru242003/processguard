import type { CatalogInfo, OpenClause } from '../api'
import { OP_LABEL } from '../labels'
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
            <div className="flex flex-wrap gap-2">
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
            </div>
            {(d.action === 'limit' || d.action === 'goal') && (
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
